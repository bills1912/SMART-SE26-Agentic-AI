"""
API MASTER ADMIN untuk backend SMART SE2026 (protokol 1, sama dengan Seemitra Lite, Auto POK, Tempa, Linkku).
Dipanggil HANYA oleh server aplikasi "Master Admin" (repo bills1912/master-admin-apps).

Keamanan: setiap permintaan ke /api/master/* ditandatangani HMAC-SHA256 dengan rahasia bersama
MASTER_API_SECRET (variabel Railway, minimal 32 karakter, sama persis dengan yang disimpan di Master Admin).
  X-Master-Waktu : waktu kirim (milidetik)  -> ditolak bila selisih > 5 menit
  X-Master-Nonce : acak sekali pakai        -> ditolak bila dipakai ulang (anti replay)
  X-Master-Tanda : hex(HMAC(rahasia, METHOD \\n PATH?QUERY \\n WAKTU \\n NONCE \\n sha256(BODY)))
Tanpa MASTER_API_SECRET, seluruh /api/master/* mati (503).

Selain itu modul ini memasang PEMANTAU ringan untuk semua /api/*: jumlah permintaan, galat, waktu respons,
per fitur dan per platform (aplikasi seluler / web), dikumpulkan per jam di koleksi `master_metrik`
(disimpan 35 hari). Tidak ada isi permintaan/percakapan yang disimpan -- hanya angka.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import string
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware import Middleware

logger = logging.getLogger("master_api")

VERSI = "1.3.0"
KOMIT = (os.environ.get("RAILWAY_GIT_COMMIT_SHA") or "")[:7] or None
RAHASIA = (os.environ.get("MASTER_API_SECRET") or "").strip()

# --------------------------------------------------------------------------------------------
# Peta fitur: awalan path -> (kode, nama, ambang "lambat" dalam ms)
# Urutan penting: awalan yang lebih panjang lebih dulu.
# --------------------------------------------------------------------------------------------
FITUR = [
    ("/api/auth/google", "masuk-google", "Masuk dengan Google", 3000),
    ("/api/auth/login", "masuk", "Masuk email & sandi", 3000),
    ("/api/auth/register", "daftar", "Pendaftaran akun", 3000),
    ("/api/auth/change-password", "ganti-sandi", "Ganti kata sandi", 3000),
    ("/api/auth", "akun", "Akun & sesi", 2000),
    ("/api/chart-narrative", "narasi", "Interpretasi chart", 20000),
    ("/api/chat/export", "ekspor-chat", "Ekspor percakapan", 5000),
    ("/api/chat", "chat", "Chat analisis AI", 45000),
    ("/api/sessions", "riwayat", "Riwayat percakapan", 2000),
    ("/api/report", "laporan", "Laporan (PDF/Word/Excel)", 15000),
    ("/api/paluta", "paluta", "Data agregat Paluta", 4000),
    ("/api/analytics", "dasbor", "Dasbor & grafik", 4000),
    ("/api/scraper", "scraper", "Pengambil data (scraper)", 5000),
    ("/api/scrape", "scraper", "Pengambil data (scraper)", 5000),
    ("/api/data", "data", "Pencarian data", 3000),
    ("/api/admin", "admin", "Konteks data (admin)", 5000),
    ("/api/stats", "status", "Status & kesehatan", 2000),
    ("/api/health", "status", "Status & kesehatan", 2000),
]
NAMA_FITUR = {k: n for _, k, n, _ in FITUR}
NAMA_FITUR["lainnya"] = "Lainnya"
AMBANG = {k: a for _, k, _, a in FITUR}


def fitur_dari_path(path: str) -> str:
    for awal, kode, _, _ in FITUR:
        if path == awal or path.startswith(awal + "/") or path.startswith(awal + "?"):
            return kode
    return "lainnya"


def platform_dari(headers: dict) -> str:
    if headers.get("x-aplikasi", "").startswith("smart-se2026-mobile"):
        return "seluler"
    ua = headers.get("user-agent", "")
    if ua.startswith("Dart/") or "dart:io" in ua or "okhttp" in ua.lower():
        return "seluler"
    if "Mozilla/" in ua:
        return "web"
    return "lainnya"


NAMA_PLATFORM = {"seluler": "Aplikasi seluler", "web": "Web", "lainnya": "Lainnya"}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sekarang() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d) -> Optional[str]:
    if not d:
        return None
    if isinstance(d, str):
        return d
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


def _ip(headers: dict, scope) -> str:
    xff = headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()[:64]
    c = scope.get("client")
    return (c[0] if c else "")[:64]


# --------------------------------------------------------------------------------------------
# Pemantau (metrik per jam, disimpan bertahap ke Mongo)
# --------------------------------------------------------------------------------------------
class Pemantau:
    def __init__(self):
        self.ember: dict = {}          # (jam, fitur, platform, versiKlien) -> angka
        self.galat = deque(maxlen=60)  # galat terbaru (di memori)
        self.token: dict = {}          # sha(token)[:24] -> {ip, ua, platform, versi, t}
        self.mulai = _sekarang()
        self._kunci = asyncio.Lock()

    def catat(self, path, metode, status, ms, platform, versi_klien, pesan=None):
        jam = _sekarang().replace(minute=0, second=0, microsecond=0)
        fitur = fitur_dari_path(path)
        k = (jam, fitur, platform, versi_klien or "")
        e = self.ember.get(k)
        if e is None:
            e = self.ember[k] = {"n": 0, "e5": 0, "e404": 0, "e4": 0, "ms": 0.0, "msmax": 0.0, "lambat": 0}
        e["n"] += 1
        if status >= 500:
            e["e5"] += 1
        elif status == 404:
            e["e404"] += 1
        elif status >= 400:
            e["e4"] += 1
        e["ms"] += ms
        e["msmax"] = max(e["msmax"], ms)
        if ms >= AMBANG.get(fitur, 5000):
            e["lambat"] += 1
        if status >= 500 or status == 404:
            # path disamarkan: angka/ID panjang diganti ':id' supaya tidak menyimpan data pribadi
            p = re.sub(r"/[0-9a-fA-F_-]{8,}", "/:id", path)[:160]
            self.galat.appendleft({"waktu": _iso(_sekarang()), "metode": metode, "path": p, "status": status,
                                   "fitur": NAMA_FITUR.get(fitur, fitur), "pesan": (pesan or "")[:200], "ms": round(ms)})

    def ingat_token(self, token: str, ip: str, ua: str, platform: str, versi: str):
        if not token:
            return
        self.token[_sha(token.encode())[:24]] = {"ip": ip, "ua": ua[:200], "platform": platform, "versi": versi, "t": time.time()}
        if len(self.token) > 5000:
            batas = time.time() - 86400 * 2
            self.token = {k: v for k, v in self.token.items() if v["t"] > batas}

    async def simpan(self, db):
        async with self._kunci:
            if not self.ember:
                return
            ember, self.ember = self.ember, {}
            try:
                for (jam, fitur, platform, versi), e in ember.items():
                    _id = f"{jam.strftime('%Y%m%d%H')}|{fitur}|{platform}|{versi}"
                    await db.master_metrik.update_one(
                        {"_id": _id},
                        {"$inc": {"n": e["n"], "e5": e["e5"], "e404": e["e404"], "e4": e["e4"], "ms": e["ms"], "lambat": e["lambat"]},
                         "$max": {"msmax": e["msmax"]},
                         "$setOnInsert": {"jam": jam, "fitur": fitur, "platform": platform, "versi": versi}},
                        upsert=True,
                    )
            except Exception as ex:  # DB putus: kembalikan ke memori agar tidak hilang
                logger.warning(f"Pemantau: gagal menyimpan metrik ({ex}); dicoba lagi nanti")
                for k, e in ember.items():
                    t = self.ember.setdefault(k, {"n": 0, "e5": 0, "e404": 0, "e4": 0, "ms": 0.0, "msmax": 0.0, "lambat": 0})
                    for f in ("n", "e5", "e404", "e4", "ms", "lambat"):
                        t[f] += e[f]
                    t["msmax"] = max(t["msmax"], e["msmax"])


pemantau = Pemantau()


# --------------------------------------------------------------------------------------------
# Pengaturan yang bisa diubah dari Master Admin (koleksi master_pengaturan, dokumen 'utama')
# --------------------------------------------------------------------------------------------
BAWAAN = {
    "pemeliharaan": False,
    "pesan_pemeliharaan": "SMART SE2026 sedang dalam pemeliharaan. Silakan coba lagi beberapa saat lagi.",
    "pendaftaran": True,
    "chat_aktif": True,
}


class Pengaturan:
    def __init__(self):
        self.nilai = dict(BAWAAN)
        self.dimuat = 0.0

    async def muat(self, db, paksa=False):
        if not paksa and time.time() - self.dimuat < 20:
            return self.nilai
        try:
            d = await db.master_pengaturan.find_one({"_id": "utama"}) or {}
            self.nilai = {**BAWAAN, **{k: v for k, v in d.items() if k in BAWAAN}}
            self.dimuat = time.time()
        except Exception:
            pass
        return self.nilai


pengaturan = Pengaturan()

# --------------------------------------------------------------------------------------------
# Kendali fitur dari Master Admin: aktif/nonaktif per peran (user/admin) atau per pengguna.
# Ditegakkan di middleware (403 kode FITUR_NONAKTIF); aplikasi seluler membaca /api/fitur-saya untuk menyembunyikan menu.
# --------------------------------------------------------------------------------------------
from kendali_fitur import Kendali  # noqa: E402

KATALOG_FITUR = [
    {"grup": "Analisis", "kode": "chat", "nama": "Chat analisis AI", "keterangan": "Bertanya dan menganalisis data lewat chat.",
     "rute": [("POST", r"^/api/chat/?$")]},
    {"grup": "Analisis", "kode": "narasi", "nama": "Interpretasi chart otomatis", "rute": [("*", r"^/api/chart-narrative")]},
    {"grup": "Analisis", "kode": "dasbor", "nama": "Dasbor & grafik", "rute": [("*", r"^/api/analytics")]},
    {"grup": "Data", "kode": "paluta", "nama": "Data agregat Paluta", "rute": [("*", r"^/api/paluta")]},
    {"grup": "Data", "kode": "cari_data", "nama": "Pencarian data", "rute": [("*", r"^/api/data/")]},
    {"grup": "Hasil", "kode": "laporan", "nama": "Unduh laporan (PDF/Word/Excel)", "rute": [("*", r"^/api/report")]},
    {"grup": "Hasil", "kode": "ekspor_chat", "nama": "Ekspor percakapan", "rute": [("*", r"^/api/chat/export")]},
    {"grup": "Hasil", "kode": "riwayat", "nama": "Riwayat percakapan", "keterangan": "Melihat & menghapus percakapan lama.",
     "rute": [("*", r"^/api/sessions")]},
]
kendali = Kendali(KATALOG_FITUR, ["peran", "pengguna"])
_kendali_dimuat = {"t": 0.0}


async def muat_kendali(db, paksa=False):
    if db is None or (not paksa and time.time() - _kendali_dimuat["t"] < 20):
        return
    try:
        d = await db.master_pengaturan.find_one({"_id": "kendali_fitur"}) or {}
        kendali.aturan = d.get("aturan") or {}
        _kendali_dimuat["t"] = time.time()
    except Exception:
        pass


# token sesi -> (user_id, role, waktu) agar middleware tidak membaca database tiap permintaan
_pemilik_token: dict = {}


async def pemilik_token(db, token: str):
    if not token or db is None:
        return None
    kunci = _sha(token.encode())[:24]
    x = _pemilik_token.get(kunci)
    if x and time.time() - x[2] < 60:
        return x
    try:
        s = await db.user_sessions.find_one({"session_token": token}, {"user_id": 1, "expires_at": 1})
        if not s:
            return None
        u = await db.users.find_one({"user_id": s["user_id"]}, {"role": 1})
        x = (s["user_id"], (u or {}).get("role", "user"), time.time())
        if len(_pemilik_token) > 5000:
            _pemilik_token.clear()
        _pemilik_token[kunci] = x
        return x
    except Exception:
        return None

# path yang tetap jalan saat pemeliharaan
BEBAS_PEMELIHARAAN = ("/api/master", "/api/health", "/api/auth/me", "/api/auth/logout", "/api/auth/google/status")
PATH_MASUK = {"/api/auth/login": "email", "/api/auth/register": "daftar", "/api/auth/google/mobile": "google"}


async def _kirim_json(send, status, isi):
    b = json.dumps(isi).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(b)).encode())]})
    await send({"type": "http.response.body", "body": b})


class PemantauMiddleware:
    """Middleware ASGI murni: pemantauan + mode pemeliharaan + catatan masuk. Dipasang DI DALAM CORS."""

    def __init__(self, app, ambil_db: Callable = None):
        self.app = app
        self.ambil_db = ambil_db

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        metode = scope.get("method", "GET")
        if metode == "OPTIONS" or not path.startswith("/api") or path.startswith("/api/master") or path.startswith("/api/sso"):
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        db = self.ambil_db() if self.ambil_db else None
        platform = platform_dari(headers)
        versi_klien = headers.get("x-aplikasi-versi", "")[:20] if platform == "seluler" else ""
        ip = _ip(headers, scope)
        ua = headers.get("user-agent", "")

        # token sesi (untuk melengkapi daftar sesi dengan perangkat & IP)
        auth = headers.get("authorization", "")
        token = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if not token:
            m = re.search(r"(?:^|;\s*)session_token=([^;]+)", headers.get("cookie", ""))
            token = m.group(1) if m else ""
        pemantau.ingat_token(token, ip, ua, platform, versi_klien)

        # pengaturan dari Master Admin
        if db is not None:
            p = await pengaturan.muat(db)
            if p["pemeliharaan"] and not path.startswith(BEBAS_PEMELIHARAAN):
                pemantau.catat(path, metode, 423, 0, platform, versi_klien)  # ditolak sengaja, bukan galat server
                return await _kirim_json(send, 503, {"detail": p["pesan_pemeliharaan"], "pemeliharaan": True})
            if not p["pendaftaran"] and path == "/api/auth/register" and metode == "POST":
                pemantau.catat(path, metode, 403, 0, platform, versi_klien)
                return await _kirim_json(send, 403, {"detail": "Pendaftaran akun baru sedang ditutup oleh pengelola."})
            if not p["chat_aktif"] and path == "/api/chat" and metode == "POST":
                pemantau.catat(path, metode, 423, 0, platform, versi_klien)
                return await _kirim_json(send, 503, {"detail": "Fitur chat analisis sedang dimatikan sementara oleh pengelola."})

        # kendali fitur dari Master Admin (per peran / pengguna)
        if db is not None and kendali.fitur_rute(metode, path):
            await muat_kendali(db)
            pemilik = await pemilik_token(db, token)
            if pemilik:
                tolak = kendali.periksa(metode, path, {"peran": pemilik[1], "penggunaId": pemilik[0]})
                if tolak:
                    pemantau.catat(path, metode, 403, 0, platform, versi_klien)
                    return await _kirim_json(send, 403, tolak)

        # tangkap body kecil untuk catatan masuk (hanya email, bukan sandi)
        jenis_masuk = PATH_MASUK.get(path) if metode == "POST" else None
        isi_masuk = bytearray()
        terima = receive
        if jenis_masuk:
            async def terima():
                pesan = await receive()
                if pesan["type"] == "http.request" and len(isi_masuk) < 8192:
                    isi_masuk.extend(pesan.get("body", b""))
                return pesan

        status = {"kode": 500}

        async def kirim(pesan):
            if pesan["type"] == "http.response.start":
                status["kode"] = pesan["status"]
            await send(pesan)

        mulai = time.perf_counter()
        galat = None
        try:
            await self.app(scope, terima, kirim)
        except Exception as ex:
            galat = f"{type(ex).__name__}: {ex}"
            status["kode"] = 500
            raise
        finally:
            ms = (time.perf_counter() - mulai) * 1000
            pemantau.catat(path, metode, status["kode"], ms, platform, versi_klien, galat)
            if jenis_masuk and db is not None:
                try:
                    email = str(json.loads(bytes(isi_masuk) or b"{}").get("email", ""))[:120].lower()
                except Exception:
                    email = ""
                k = status["kode"]
                awal = {"email": "", "daftar": "pendaftaran ", "google": "Google "}[jenis_masuk]
                if k < 300:
                    hasil = f"berhasil ({'pendaftaran' if jenis_masuk == 'daftar' else 'Google' if jenis_masuk == 'google' else 'email & sandi'})"
                elif k == 401:
                    hasil = "gagal: email atau kata sandi salah"
                elif k == 403:
                    hasil = f"ditolak: {awal}akun nonaktif / ditutup".replace("  ", " ")
                elif k == 400:
                    hasil = f"gagal: {awal}data tidak valid / sudah terdaftar".strip()
                else:
                    hasil = f"gagal: galat server ({k})"
                asyncio.create_task(_catat_masuk(db, email or "(tanpa email)", ip, ua, hasil, platform))


async def _catat_masuk(db, username, ip, ua, hasil, platform):
    try:
        await db.master_log_masuk.insert_one({"waktu": _sekarang(), "username": username, "ip": ip, "perangkat": ua[:250],
                                              "hasil": hasil, "platform": platform})
    except Exception as ex:
        logger.debug(f"catat masuk gagal: {ex}")


# --------------------------------------------------------------------------------------------
# Router /api/master/*
# --------------------------------------------------------------------------------------------
def buat_router(ambil_db: Callable, ambil_analis: Callable) -> APIRouter:
    r = APIRouter(prefix="/api/master", include_in_schema=False)
    nonce_terpakai: dict = {}

    async def periksa(request: Request) -> dict:
        if len(RAHASIA) < 32:
            raise HTTPException(503, "API Master belum diaktifkan (MASTER_API_SECRET belum diatur).")
        h = request.headers
        try:
            waktu = int(h.get("x-master-waktu", ""))
        except ValueError:
            raise HTTPException(401, "Waktu permintaan tidak valid.")
        if abs(time.time() * 1000 - waktu) > 5 * 60e3:
            raise HTTPException(401, "Waktu permintaan tidak valid.")
        nonce = h.get("x-master-nonce", "")
        batas = time.time() - 660
        for k in [k for k, v in nonce_terpakai.items() if v < batas]:
            nonce_terpakai.pop(k, None)
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce) or nonce in nonce_terpakai:
            raise HTTPException(401, "Permintaan ditolak (nonce).")
        mentah = await request.body()
        jalur = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        harap = hmac.new(RAHASIA.encode(), f"{request.method}\n{jalur}\n{waktu}\n{nonce}\n{_sha(mentah)}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(harap, h.get("x-master-tanda", "")):
            raise HTTPException(401, "Tanda tangan Master Admin tidak valid.")
        nonce_terpakai[nonce] = time.time()
        try:
            return json.loads(mentah) if mentah else {}
        except Exception:
            raise HTTPException(400, "Format data tidak valid.")

    def db():
        d = ambil_db()
        if d is None:
            raise HTTPException(503, "Database belum siap.")
        return d

    async def riwayat(aksi: str, rincian: str):
        try:
            await db().master_riwayat.insert_one({"waktu": _sekarang(), "aksi": aksi, "rincian": rincian[:300]})
        except Exception:
            pass

    @r.get("/info")
    async def info(request: Request):
        await periksa(request)
        d = db()
        jumlah = await d.users.count_documents({"nonaktif": {"$ne": True}})
        terakhir = await d.user_sessions.find({}, {"last_activity": 1}).sort("last_activity", -1).limit(1).to_list(1)
        return {
            "aplikasi": "smart-se2026", "nama": "SMART SE2026", "protokol": 1, "versi": VERSI, "komit": KOMIT,
            "keterangan": "Backend aplikasi seluler SMART SE2026: chat analisis AI, laporan, dan data agregat Paluta",
            "peran": [
                {"kode": "user", "nama": "Pengguna", "keterangan": "Memakai chat analisis, riwayat, dan laporan"},
                {"kode": "admin", "nama": "Admin", "keterangan": "Ditambah akses konteks data (refresh deskripsi data)"},
            ],
            "jumlahSatker": 0, "jumlahPengguna": jumlah,
            "aktivitasTerakhir": _iso(terakhir[0].get("last_activity")) if terakhir else None,
            "logo": "/logo.png",
            "caraBuatPengguna": "sandi", "multiSatker": False, "jenis": "seluler",
            "isianAkun": {"label": "Email", "bantuan": "Email untuk masuk di aplikasi. Akun Google dengan email yang sama otomatis terhubung.", "jenis": "email"},
            "fitur": ["statistik", "pantauan", "log-masuk", "sesi", "pengaturan", "riwayat", "hapus-pengguna", "kendali-fitur"],
        }

    async def _aktif_sejak(d, sejak: datetime) -> int:
        return len(await d.user_sessions.distinct("user_id", {"last_activity": {"$gte": sejak}}))

    async def _ringkas_metrik(d, sejak: datetime):
        await pemantau.simpan(d)
        hasil = await d.master_metrik.aggregate([
            {"$match": {"jam": {"$gte": sejak}}},
            {"$group": {"_id": None, "n": {"$sum": "$n"}, "e5": {"$sum": "$e5"}, "e404": {"$sum": "$e404"}, "ms": {"$sum": "$ms"}}},
        ]).to_list(1)
        return hasil[0] if hasil else {"n": 0, "e5": 0, "e404": 0, "ms": 0}

    @r.get("/statistik")
    async def statistik(request: Request):
        await periksa(request)
        d = db()
        kini = _sekarang()
        h1, h7 = kini - timedelta(days=1), kini - timedelta(days=7)
        total = await d.users.count_documents({})
        nonaktif = await d.users.count_documents({"nonaktif": True})
        baru7 = await d.users.count_documents({"created_at": {"$gte": h7}})
        chat7 = await d.chat_sessions.count_documents({"created_at": {"$gte": h7.replace(tzinfo=None)}})
        chat_total = await d.chat_sessions.estimated_document_count()
        m = await _ringkas_metrik(d, kini - timedelta(hours=24))
        persen = (m["e5"] / m["n"] * 100) if m["n"] else 0
        gagal24 = await d.master_log_masuk.count_documents({"waktu": {"$gte": h1}, "hasil": {"$regex": "^(gagal|ditolak)"}})
        p = await pengaturan.muat(d)
        return {"kartu": [
            {"label": "Pengguna terdaftar", "nilai": total - nonaktif},
            {"label": "Aktif 24 jam", "nilai": await _aktif_sejak(d, h1)},
            {"label": "Aktif 7 hari", "nilai": await _aktif_sejak(d, h7)},
            {"label": "Pengguna baru 7 hari", "nilai": baru7},
            {"label": "Percakapan 7 hari", "nilai": chat7},
            {"label": "Total percakapan", "nilai": chat_total},
            {"label": "Permintaan API 24 jam", "nilai": m["n"]},
            {"label": "Galat server 24 jam", "nilai": f"{persen:.1f}%", "peringatan": persen >= 5},
            {"label": "Gagal masuk 24 jam", "nilai": gagal24, "peringatan": gagal24 >= 10},
            {"label": "Mode pemeliharaan", "nilai": "Aktif" if p["pemeliharaan"] else "Mati", "peringatan": bool(p["pemeliharaan"])},
        ]}

    @r.get("/pantauan")
    async def pantauan(request: Request, jam: int = 24):
        await periksa(request)
        d = db()
        jam = max(1, min(720, jam))
        kini = _sekarang()
        sejak = (kini - timedelta(hours=jam - 1)).replace(minute=0, second=0, microsecond=0)
        await pemantau.simpan(d)
        baris = await d.master_metrik.find({"jam": {"$gte": sejak}}).to_list(None)

        harian = jam > 72
        seri: dict = {}
        fitur: dict = {}
        platform: dict = {}
        versi: dict = {}
        tot = {"n": 0, "e5": 0, "e404": 0, "e4": 0, "ms": 0.0, "lambat": 0}
        for b in baris:
            j = b["jam"] if b["jam"].tzinfo else b["jam"].replace(tzinfo=timezone.utc)
            kunci = j.replace(hour=0) if harian else j
            s = seri.setdefault(kunci, {"permintaan": 0, "galat": 0})
            s["permintaan"] += b["n"]
            s["galat"] += b["e5"]
            f = fitur.setdefault(b["fitur"], {"n": 0, "e5": 0, "e404": 0, "e4": 0, "ms": 0.0, "msmax": 0.0, "lambat": 0})
            for k in ("n", "e5", "e404", "e4", "ms", "lambat"):
                f[k] += b.get(k, 0)
                tot[k] += b.get(k, 0)
            f["msmax"] = max(f["msmax"], b.get("msmax", 0))
            platform[b["platform"]] = platform.get(b["platform"], 0) + b["n"]
            if b.get("versi"):
                versi[b["versi"]] = versi.get(b["versi"], 0) + b["n"]

        # deret waktu lengkap (jam/hari kosong tetap tampil sebagai 0)
        langkah = timedelta(days=1) if harian else timedelta(hours=1)
        t = sejak.replace(hour=0) if harian else sejak
        deret = []
        while t <= kini:
            s = seri.get(t, {"permintaan": 0, "galat": 0})
            deret.append({"waktu": _iso(t), **s})
            t += langkah

        daftar_fitur = []
        for kode, f in sorted(fitur.items(), key=lambda x: -x[1]["n"]):
            n = f["n"]
            rata = f["ms"] / n if n else 0
            e5p = f["e5"] / n * 100 if n else 0
            e404p = f["e404"] / n * 100 if n else 0
            if n == 0:
                st, cat = "sepi", "Belum dipakai"
            elif e5p >= 5:
                st, cat = "bermasalah", f"{f['e5']} galat server ({e5p:.1f}%)"
            elif e404p >= 50:
                st, cat = "bermasalah", f"{f['e404']} permintaan ke endpoint yang tidak ada (404) — kemungkinan fitur di aplikasi belum punya backend"
            elif rata >= AMBANG.get(kode, 5000) or (f["lambat"] / n) >= 0.2:
                st, cat = "lambat", f"Rata-rata {rata / 1000:.1f} dtk, {f['lambat']} permintaan melewati ambang {AMBANG.get(kode, 5000) / 1000:.0f} dtk"
            elif f["e5"] or f["e404"]:
                st, cat = "sehat", f"Sesekali galat: {f['e5']} galat server, {f['e404']} tidak ditemukan"
            else:
                st, cat = "sehat", "Berjalan normal"
            daftar_fitur.append({
                "kode": kode, "nama": NAMA_FITUR.get(kode, kode), "permintaan": n, "galat": f["e5"], "tidakDitemukan": f["e404"],
                "ditolak": f["e4"], "rataMs": round(rata), "maksMs": round(f["msmax"]), "lambat": f["lambat"], "status": st, "catatan": cat,
            })

        # kesehatan komponen (diperiksa saat ini juga)
        kesehatan = []
        try:
            t0 = time.perf_counter()
            await d.command("ping")
            ms = (time.perf_counter() - t0) * 1000
            kesehatan.append({"nama": "Database (MongoDB)", "status": "baik" if ms < 800 else "lambat", "keterangan": f"Ping {ms:.0f} ms"})
        except Exception as ex:
            kesehatan.append({"nama": "Database (MongoDB)", "status": "gangguan", "keterangan": f"{type(ex).__name__}"})
        analis = ambil_analis()
        kesehatan.append({"nama": "Mesin analisis AI", "status": "baik" if analis else "gangguan",
                          "keterangan": "Siap" if analis else "Belum terinisialisasi — chat analisis tidak akan berjalan"})
        from llm import penyedia as llm_penyedia, nama_model as llm_model, siap as llm_siap
        kunci_llm = llm_siap()
        kesehatan.append({"nama": "Kunci model bahasa (LLM)", "status": "baik" if kunci_llm else "gangguan",
                          "keterangan": f"{'Claude' if llm_penyedia() == 'anthropic' else 'Gemini'} · {llm_model()}" if kunci_llm
                          else ("ANTHROPIC_API_KEY belum diatur" if llm_penyedia() == "anthropic" else "GEMINI_API_KEY belum diatur")})
        google = bool(os.environ.get("GOOGLE_CLIENT_ID"))
        kesehatan.append({"nama": "Masuk dengan Google", "status": "baik" if google else "gangguan",
                          "keterangan": "Terkonfigurasi" if google else "GOOGLE_CLIENT_ID belum diatur"})
        p = await pengaturan.muat(d)
        if p["pemeliharaan"]:
            kesehatan.append({"nama": "Mode pemeliharaan", "status": "lambat", "keterangan": "Aktif — pengguna melihat pesan pemeliharaan"})
        if not p["chat_aktif"]:
            kesehatan.append({"nama": "Chat analisis AI", "status": "lambat", "keterangan": "Dimatikan dari Master Admin"})

        n = tot["n"]
        rata_chat = next((f["rataMs"] for f in daftar_fitur if f["kode"] == "chat"), 0)
        ringkasan = [
            {"label": f"Permintaan {jam} jam" if jam <= 72 else f"Permintaan {jam // 24} hari", "nilai": n},
            {"label": "Galat server", "nilai": f"{(tot['e5'] / n * 100) if n else 0:.1f}%", "peringatan": bool(n and tot["e5"] / n >= 0.05)},
            {"label": "Endpoint tidak ada (404)", "nilai": tot["e404"], "peringatan": tot["e404"] > 0},
            {"label": "Rata-rata respons", "nilai": f"{(tot['ms'] / n) if n else 0:.0f} ms"},
            {"label": "Rata-rata chat AI", "nilai": f"{rata_chat / 1000:.1f} dtk" if rata_chat else "-"},
            {"label": "Fitur bermasalah", "nilai": sum(1 for f in daftar_fitur if f["status"] == "bermasalah"),
             "peringatan": any(f["status"] == "bermasalah" for f in daftar_fitur)},
        ]
        galat_db = await d.master_galat.find({}, {"_id": 0}).sort("waktu", -1).limit(30).to_list(30)
        galat = [{k: v for k, v in g.items() if k != "_disimpan"} for g in list(pemantau.galat)[:30]] or [{**g, "waktu": _iso(g["waktu"])} for g in galat_db]
        return {
            "jam": jam, "satuan": "hari" if harian else "jam",
            "ringkasan": ringkasan, "kesehatan": kesehatan, "seri": deret, "fitur": daftar_fitur,
            "platform": [{"nama": NAMA_PLATFORM.get(k, k), "permintaan": v} for k, v in sorted(platform.items(), key=lambda x: -x[1])],
            "versiKlien": [{"nama": f"v{k}", "permintaan": v} for k, v in sorted(versi.items(), key=lambda x: -x[1])],
            "galatTerakhir": galat,
            "aktifSejak": _iso(pemantau.mulai),
        }

    # ---------------- Pengguna ----------------
    @r.get("/pengguna")
    async def pengguna(request: Request):
        await periksa(request)
        d = db()
        users = await d.users.find({}, {"_id": 0, "password": 0}).sort("created_at", -1).limit(2000).to_list(None)
        jumlah_chat = {x["_id"]: x["n"] for x in await d.chat_sessions.aggregate(
            [{"$group": {"_id": "$user_id", "n": {"$sum": 1}}}]).to_list(None)}
        hasil = []
        for u in users:
            metode = "Google" if u.get("auth_provider") == "google" or u.get("google_id") else "Email & sandi"
            hasil.append({
                "id": u["user_id"], "username": u.get("email", ""), "nama": u.get("name") or u.get("email", ""),
                "peran": u.get("role", "user"), "aktif": not u.get("nonaktif", False),
                "loginTerakhir": _iso(u.get("last_login")), "dibuatPada": _iso(u.get("created_at")),
                "keterangan": f"{metode} · {jumlah_chat.get(u['user_id'], 0)} percakapan"
                              + (" · peran dikunci dari Master Admin" if u.get("peran_dari_master") else ""),
            })
        return hasil

    def _sandi_acak(n=12):
        huruf = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        return "".join(secrets.choice(huruf) for _ in range(n))

    @r.post("/pengguna")
    async def tambah_pengguna(request: Request):
        b = await periksa(request)
        d = db()
        email = str(b.get("username", "")).strip().lower()[:120]
        nama = str(b.get("nama", "")).strip()[:100]
        peran = b.get("peran", "user")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(400, "Isi email yang valid.")
        if len(nama) < 2:
            raise HTTPException(400, "Nama minimal 2 karakter.")
        if peran not in ("user", "admin"):
            raise HTTPException(400, "Peran tidak dikenal.")
        if await d.users.find_one({"email": email}):
            raise HTTPException(409, "Email sudah terdaftar.")
        from auth_service import pwd_context
        sandi = _sandi_acak()
        user_id = f"user_{secrets.token_hex(6)}"
        await d.users.insert_one({
            "user_id": user_id, "email": email, "name": nama, "password": pwd_context.hash(sandi), "picture": None,
            "auth_provider": "email", "role": peran, "peran_dari_master": True,
            "created_at": _sekarang(), "last_login": None,
        })
        await riwayat("tambah_pengguna", f"{email} ({peran})")
        return {"id": user_id, "passwordSementara": sandi}

    @r.patch("/pengguna/{uid}")
    async def ubah_pengguna(uid: str, request: Request):
        b = await periksa(request)
        d = db()
        u = await d.users.find_one({"user_id": uid})
        if not u:
            raise HTTPException(404, "Pengguna tidak ditemukan.")
        ubah, catatan, sandi = {}, [], None
        if isinstance(b.get("nama"), str) and len(b["nama"].strip()) >= 2:
            ubah["name"] = b["nama"].strip()[:100]
            catatan.append("nama diubah")
        if b.get("peran") is not None:
            if b["peran"] not in ("user", "admin"):
                raise HTTPException(400, "Peran tidak dikenal.")
            ubah["role"] = b["peran"]
            ubah["peran_dari_master"] = True
            catatan.append(f"peran → {b['peran']}")
        cabut = False
        if isinstance(b.get("aktif"), bool) and b["aktif"] == bool(u.get("nonaktif")):
            ubah["nonaktif"] = not b["aktif"]
            cabut = cabut or not b["aktif"]
            catatan.append("diaktifkan" if b["aktif"] else "dinonaktifkan")
        if b.get("resetPassword") is True:
            from auth_service import pwd_context
            sandi = _sandi_acak()
            ubah["password"] = pwd_context.hash(sandi)
            cabut = True
            catatan.append("kata sandi direset" + (" (akun Google kini juga bisa masuk dengan email & sandi)" if not u.get("password") else ""))
        if ubah:
            await d.users.update_one({"user_id": uid}, {"$set": ubah})
        if cabut:
            await d.user_sessions.delete_many({"user_id": uid})
        if catatan:
            await riwayat("ubah_pengguna", f"{u.get('email')}: {', '.join(catatan)}")
        return {"ok": True, "passwordSementara": sandi}

    @r.post("/pengguna/{uid}/hapus")
    async def hapus_pengguna(uid: str, request: Request):
        """Hapus akun permanen beserta sesi dan riwayat chat-nya. Wajib konfirmasi email."""
        b = await periksa(request)
        d = db()
        u = await d.users.find_one({"user_id": uid})
        if not u:
            raise HTTPException(404, "Pengguna tidak ditemukan.")
        if str(b.get("konfirmasi", "")).strip().lower() != str(u.get("email", "")).lower():
            raise HTTPException(400, "Konfirmasi email tidak cocok.")
        await d.user_sessions.delete_many({"user_id": uid})
        chat = await d.chat_sessions.delete_many({"user_id": uid})
        await d.users.delete_many({"user_id": uid})
        await riwayat("hapus_pengguna", f"{u.get('email')} ({chat.deleted_count} percakapan ikut dihapus)")
        return {"ok": True}

    # ---------------- Pengaturan ----------------
    @r.get("/pengaturan")
    async def ambil_pengaturan(request: Request):
        await periksa(request)
        p = await pengaturan.muat(db(), paksa=True)
        return {"bagian": [
            {"judul": "Ketersediaan aplikasi", "keterangan": "Berlaku langsung untuk aplikasi seluler & web (paling lama 20 detik).",
             "isian": [
                 {"kunci": "pemeliharaan", "label": "Mode pemeliharaan", "jenis": "saklar", "nilai": p["pemeliharaan"],
                  "bantuan": "Semua fitur menolak permintaan dengan pesan di bawah. Status kesehatan tetap bisa dipantau."},
                 {"kunci": "pesan_pemeliharaan", "label": "Pesan pemeliharaan", "jenis": "teks", "nilai": p["pesan_pemeliharaan"],
                  "bantuan": "Ditampilkan di aplikasi saat mode pemeliharaan aktif."},
                 {"kunci": "chat_aktif", "label": "Chat analisis AI", "jenis": "saklar", "nilai": p["chat_aktif"],
                  "bantuan": "Matikan sementara bila kuota/biaya model bahasa perlu dihemat. Fitur lain tetap jalan."},
             ]},
            {"judul": "Akun", "keterangan": "Siapa yang boleh membuat akun baru.",
             "isian": [
                 {"kunci": "pendaftaran", "label": "Pendaftaran email & sandi dari aplikasi", "jenis": "saklar", "nilai": p["pendaftaran"],
                  "bantuan": "Bila dimatikan, akun baru hanya dibuat dari Master Admin (masuk dengan Google tetap bisa)."},
             ]},
        ]}

    @r.patch("/pengaturan")
    async def ubah_pengaturan(request: Request):
        b = await periksa(request)
        n = b.get("nilai") or {}
        d = db()
        p = dict(await pengaturan.muat(d, paksa=True))
        for k in ("pemeliharaan", "pendaftaran", "chat_aktif"):
            if k in n:
                if not isinstance(n[k], bool):
                    raise HTTPException(400, f"Nilai {k} tidak valid.")
                p[k] = n[k]
        if "pesan_pemeliharaan" in n:
            t = str(n["pesan_pemeliharaan"]).strip()[:300]
            if len(t) < 5:
                raise HTTPException(400, "Pesan pemeliharaan minimal 5 karakter.")
            p["pesan_pemeliharaan"] = t
        await d.master_pengaturan.update_one({"_id": "utama"}, {"$set": p}, upsert=True)
        await pengaturan.muat(d, paksa=True)
        await riwayat("ubah_pengaturan", ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in n.items())[:300])
        return {"ok": True}

    # ---------------- Kendali fitur ----------------
    @r.get("/kendali-fitur")
    async def ambil_kendali(request: Request):
        await periksa(request)
        d = db()
        await muat_kendali(d, paksa=True)
        hasil = kendali.untuk_master([{"kode": "user", "nama": "Pengguna"}, {"kode": "admin", "nama": "Admin"}])
        ids = list({p["penggunaId"] for f in hasil["fitur"] for p in f["pengecualian"] if p.get("penggunaId") is not None})
        if ids:
            nama = {u["user_id"]: f'{u.get("name") or u.get("email")} ({u.get("email")})'
                    for u in await d.users.find({"user_id": {"$in": ids}}, {"user_id": 1, "name": 1, "email": 1}).to_list(None)}
            for f in hasil["fitur"]:
                f["pengecualian"] = [{**p, "label": nama.get(p.get("penggunaId"), p.get("label"))} for p in f["pengecualian"]]
        hasil["catatan"] = "Berlaku untuk aplikasi seluler & web. Masuk, akun, dan status kesehatan selalu aktif."
        return hasil

    @r.patch("/kendali-fitur")
    async def ubah_kendali(request: Request):
        b = await periksa(request)
        d = db()
        await muat_kendali(d, paksa=True)
        try:
            baru = kendali.validasi(b, ["user", "admin"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        aturan = {**kendali.aturan, b["kode"]: baru}
        await d.master_pengaturan.update_one({"_id": "kendali_fitur"}, {"$set": {"aturan": aturan}}, upsert=True)
        await muat_kendali(d, paksa=True)
        await riwayat("ubah_kendali_fitur", f'{b["kode"]}: {"aktif" if baru["aktif"] else "nonaktif"} untuk semua, {len(baru["pengecualian"])} pengecualian')
        return {"ok": True}

    # ---------------- Catatan masuk, sesi, riwayat ----------------
    @r.get("/log-masuk")
    async def log_masuk(request: Request, batas: int = 150):
        await periksa(request)
        batas = max(1, min(300, batas))
        rows = await db().master_log_masuk.find({}).sort("waktu", -1).limit(batas).to_list(batas)
        return [{"id": str(x["_id"]), "waktu": _iso(x["waktu"]), "username": x.get("username"), "ip": x.get("ip"),
                 "perangkat": x.get("perangkat"), "hasil": x.get("hasil"),
                 "berhasil": not re.match(r"^(gagal|ditolak)", x.get("hasil", ""))} for x in rows]

    @r.get("/sesi")
    async def sesi(request: Request):
        await periksa(request)
        d = db()
        kini = _sekarang()
        rows = await d.user_sessions.find({"expires_at": {"$gt": kini}}).sort("last_activity", -1).limit(300).to_list(300)
        ids = list({x["user_id"] for x in rows})
        email = {u["user_id"]: u.get("email") for u in await d.users.find({"user_id": {"$in": ids}}, {"user_id": 1, "email": 1}).to_list(None)}
        hasil = []
        for x in rows:
            info = pemantau.token.get(_sha(x["session_token"].encode())[:24], {})
            perangkat = info.get("ua")
            if info.get("platform") == "seluler":
                perangkat = f"Aplikasi seluler{(' v' + info['versi']) if info.get('versi') else ''} · {perangkat or ''}".strip(" ·")
            hasil.append({"id": _sha(x["session_token"].encode())[:24], "username": email.get(x["user_id"], x["user_id"]),
                          "ip": info.get("ip"), "perangkat": perangkat, "dibuat": _iso(x.get("created_at")),
                          "terakhirAktif": _iso(x.get("last_activity") or x.get("created_at")), "lewatMasterAdmin": False})
        return hasil

    @r.post("/sesi/cabut")
    async def cabut_sesi(request: Request):
        b = await periksa(request)
        d = db()
        target = str(b.get("id", ""))
        async for x in d.user_sessions.find({}, {"session_token": 1, "user_id": 1}):
            if _sha(x["session_token"].encode())[:24] == target:
                await d.user_sessions.delete_one({"_id": x["_id"]})
                await riwayat("cabut_sesi", x["user_id"])
                return {"ok": True}
        raise HTTPException(404, "Sesi tidak ditemukan.")

    @r.get("/riwayat")
    async def lihat_riwayat(request: Request, batas: int = 150):
        await periksa(request)
        batas = max(1, min(300, batas))
        rows = await db().master_riwayat.find({}).sort("waktu", -1).limit(batas).to_list(batas)
        return [{"id": str(x["_id"]), "waktu": _iso(x["waktu"]), "aksi": x["aksi"], "objek": x.get("rincian"),
                 "username": "Master Admin"} for x in rows]

    return r


def pasang_master_admin(app, ambil_db: Callable, ambil_analis: Callable):
    """Pasang pemantau + router Master Admin. Panggil SEBELUM rute catch-all SPA didaftarkan."""
    # Ditaruh di akhir daftar => lapisan paling dalam (di dalam CORS), sehingga respons
    # pemeliharaan tetap membawa header CORS untuk versi web.
    app.user_middleware.append(Middleware(PemantauMiddleware, ambil_db=ambil_db))
    app.include_router(buat_router(ambil_db, ambil_analis))

    @app.get("/api/fitur-saya", include_in_schema=False)
    async def fitur_saya(request: Request):
        """Fitur yang dimatikan dari Master Admin untuk akun ini (aplikasi menyembunyikan menunya)."""
        auth = request.headers.get("authorization", "")
        token = auth[7:].strip() if auth.startswith("Bearer ") else (request.cookies.get("session_token") or "")
        d = ambil_db()
        await muat_kendali(d)
        pemilik = await pemilik_token(d, token)
        if not pemilik:
            return {"fiturNonaktif": [], "masuk": False}
        return {"fiturNonaktif": kendali.nonaktif({"peran": pemilik[1], "penggunaId": pemilik[0]}), "masuk": True}

    from fastapi.responses import FileResponse
    from pathlib import Path
    logo = Path(__file__).resolve().parent / "static_master" / "logo.png"

    @app.get("/logo.png", include_in_schema=False)
    async def logo_aplikasi():
        if not logo.exists():
            raise HTTPException(404)
        return FileResponse(logo, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    async def berkala():
        indeks_dibuat = False
        while True:
            await asyncio.sleep(60)
            d = ambil_db()
            if d is None:
                continue
            if not indeks_dibuat:
                try:
                    await d.master_metrik.create_index("jam", expireAfterSeconds=35 * 86400)
                    await d.master_log_masuk.create_index("waktu", expireAfterSeconds=90 * 86400)
                    await d.master_galat.create_index("waktu", expireAfterSeconds=14 * 86400)
                    await d.master_riwayat.create_index("waktu", expireAfterSeconds=365 * 86400)
                    indeks_dibuat = True
                except Exception as ex:
                    logger.warning(f"Indeks Master Admin belum dibuat: {ex}")
            await pemantau.simpan(d)
            # galat baru -> disimpan agar tetap ada setelah restart
            baru = [g for g in list(pemantau.galat) if not g.get("_disimpan")]
            for g in baru:
                g["_disimpan"] = True
            if baru:
                try:
                    await d.master_galat.insert_many([{k: v for k, v in g.items() if k != "_disimpan"} | {"waktu": datetime.fromisoformat(g["waktu"])} for g in baru])
                except Exception:
                    for g in baru:
                        g["_disimpan"] = False

    @app.on_event("startup")
    async def mulai_berkala():
        asyncio.create_task(berkala())

    @app.on_event("shutdown")
    async def simpan_akhir():
        d = ambil_db()
        if d is not None:
            await pemantau.simpan(d)

    logger.info(f"✓ Master Admin API terpasang (v{VERSI}){'' if len(RAHASIA) >= 32 else ' — MASTER_API_SECRET belum diatur, /api/master/* = 503'}")
