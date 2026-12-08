"""
KENDALI FITUR — fitur yang bisa dinyalakan/dimatikan dari Master Admin (fitur protokol 'kendali-fitur'),
untuk semua, per peran, atau per pengguna. Sama dengan versi TypeScript di aplikasi lain:
pengecualian paling khusus menang (pengguna=4, satker=2, peran=1, dijumlah); bila seimbang "nonaktif" menang;
tanpa pengecualian yang cocok berlaku nilai `aktif` fitur itu.
"""
from __future__ import annotations

import re

KODE_GALAT = "FITUR_NONAKTIF"
_POLA_ID = re.compile(r"^[\w.@:-]{1,80}$")


def _skor(p: dict) -> int:
    return (4 if p.get("penggunaId") is not None else 0) + (2 if p.get("satkerId") is not None else 0) + (1 if p.get("peran") else 0)


def _cocok(p: dict, k: dict) -> bool:
    return ((p.get("satkerId") is None or p.get("satkerId") == k.get("satkerId"))
            and (not p.get("peran") or p.get("peran") == k.get("peran"))
            and (p.get("penggunaId") is None or str(p.get("penggunaId")) == str(k.get("penggunaId") or "")))


def aktif_untuk(a: dict | None, k: dict) -> bool:
    if not a:
        return True
    terbaik, hasil = -1, bool(a.get("aktif", True))
    for p in a.get("pengecualian") or []:
        if not _cocok(p, k):
            continue
        s = _skor(p)
        if s > terbaik:
            terbaik, hasil = s, bool(p.get("aktif"))
        elif s == terbaik and not p.get("aktif"):
            hasil = False
    return hasil


class Kendali:
    """katalog: [{kode, nama, keterangan?, grup?, catatan?, rute?: [(metode, regex)]}]; aturan disimpan pemanggil."""

    def __init__(self, katalog: list[dict], cakupan: list[str]):
        self.katalog = katalog
        self.cakupan = cakupan
        self.aturan: dict = {}
        self._kode = {f["kode"] for f in katalog}

    def aktif(self, kode: str, k: dict) -> bool:
        return aktif_untuk(self.aturan.get(kode), k)

    def nonaktif(self, k: dict) -> list[str]:
        return [f["kode"] for f in self.katalog if not self.aktif(f["kode"], k)]

    def fitur_rute(self, metode: str, path: str) -> dict | None:
        m = metode.upper()
        for f in self.katalog:
            for mm, pola in f.get("rute", []):
                if (mm == "*" or mm == m or (mm == "UBAH" and m not in ("GET", "HEAD"))) and re.search(pola, path):
                    return f
        return None

    def periksa(self, metode: str, path: str, k: dict) -> dict | None:
        f = self.fitur_rute(metode, path)
        if not f or self.aktif(f["kode"], k):
            return None
        pesan = f'Fitur "{f["nama"]}" sedang dinonaktifkan untuk akun Anda oleh pengelola (Master Admin).'
        return {"detail": pesan, "pesan": pesan, "kode": KODE_GALAT, "fitur": f["kode"]}

    def untuk_master(self, peran: list[dict]) -> dict:
        fitur = []
        for f in self.katalog:
            a = self.aturan.get(f["kode"]) or {"aktif": True, "pengecualian": []}
            fitur.append({"kode": f["kode"], "nama": f["nama"], "keterangan": f.get("keterangan"), "grup": f.get("grup"),
                          "catatan": f.get("catatan"), "aktif": a["aktif"], "pengecualian": a["pengecualian"]})
        return {"cakupan": self.cakupan, "peran": peran, "fitur": fitur}

    def validasi(self, b: dict, peran_sah: list[str]) -> dict:
        """Kembalikan aturan baru (belum disimpan) untuk b['kode'] atau lempar ValueError."""
        if not isinstance(b, dict) or str(b.get("kode")) not in self._kode:
            raise ValueError("Fitur tidak dikenal.")
        if not isinstance(b.get("aktif"), bool) or not isinstance(b.get("pengecualian"), list) or len(b["pengecualian"]) > 300:
            raise ValueError("Data tidak valid.")
        daftar, sudah = [], set()
        for x in b["pengecualian"]:
            if not isinstance(x, dict) or not isinstance(x.get("aktif"), bool):
                raise ValueError("Data pengecualian tidak valid.")
            p = {"aktif": x["aktif"]}
            if x.get("satkerId") is not None:
                if "satker" not in self.cakupan or not isinstance(x["satkerId"], int):
                    raise ValueError("Satker tidak berlaku di aplikasi ini.")
                p["satkerId"] = x["satkerId"]
            if x.get("peran"):
                if "peran" not in self.cakupan or str(x["peran"]) not in peran_sah:
                    raise ValueError(f'Peran "{x["peran"]}" tidak dikenal.')
                p["peran"] = str(x["peran"])
            if x.get("penggunaId") not in (None, ""):
                if "pengguna" not in self.cakupan or not _POLA_ID.match(str(x["penggunaId"])):
                    raise ValueError("Pengguna tidak valid.")
                p["penggunaId"] = x["penggunaId"]
            if p.get("satkerId") is None and not p.get("peran") and p.get("penggunaId") is None:
                raise ValueError("Pengecualian harus menyebut satker, peran, atau pengguna.")
            if isinstance(x.get("label"), str) and x["label"].strip():
                p["label"] = x["label"].strip()[:160]
            kunci = f'{p.get("satkerId", "")}|{p.get("peran", "")}|{p.get("penggunaId", "")}'
            if kunci in sudah:
                continue
            sudah.add(kunci)
            daftar.append(p)
        return {"aktif": b["aktif"], "pengecualian": daftar}
