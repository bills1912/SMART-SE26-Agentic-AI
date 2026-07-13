import google.generativeai as genai
import os
import json
from typing import Dict, Any, List, Optional
from models import PolicyRecommendation, PolicyCategory
import logging

logger = logging.getLogger(__name__)


class InsightGenerationAgent:
    """Agent untuk generate insights dan policy recommendations.

    RIWAYAT PERBAIKAN PENTING: versi sebelumnya HARDCODE kata "provinsi" dan
    "usaha" di system prompt, di teks insight fallback, dan bahkan di
    rekomendasi kebijakan default -- jadi walau user tanya soal kecamatan
    atau soal pendapatan/aset (bukan jumlah usaha), hasilnya tetap
    menyebut "provinsi" dan menghitung sbg kalau semuanya soal jumlah
    usaha. Ini pernah menghasilkan insight yang matematisnya rusak (mis.
    "293.6% dari total", "52,844,720.49689441 usaha") karena angka
    finansial ditampilkan seolah angka hitung usaha, tanpa pembulatan.

    Sekarang seluruh prompt & fallback membaca entity_label/metric_label/
    data_source_label dari hasil finalizer DS-STAR (Phase 3) supaya insight
    & rekomendasi SELALU cocok dengan apa yang sebenarnya ditanyakan --
    entitas wilayahnya (provinsi/kecamatan) MAUPUN metriknya (jumlah usaha/
    pendapatan/aset/tingkat adopsi/dst).
    """

    def __init__(self):
        self.api_key = os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')
        if self.api_key:
            genai.configure(api_key=self.api_key)
        self.model_name = os.environ.get('LLM_MODEL', 'gemini-2.0-flash-exp')

    async def generate_insights(
        self,
        analysis: Dict[str, Any],
        aggregated_data: Dict[str, Any],
        user_query: str,
        language: str = "Indonesian"
    ) -> Dict[str, Any]:
        """Generate insights dari hasil analisis."""

        entity_label = analysis.get('entity_label') or 'Provinsi'
        metric_label = analysis.get('metric_label') or 'Jumlah Usaha'
        data_source_label = analysis.get('data_source_label') or 'Sensus Ekonomi 2016'

        if not self.api_key:
            return self._fallback_insights(analysis, aggregated_data, entity_label, metric_label)

        context = self._prepare_context(
            analysis, aggregated_data, user_query, entity_label, metric_label, data_source_label
        )

        system_prompt = f"""Anda adalah ahli analisis ekonomi dan kebijakan publik yang fokus pada data Sensus Ekonomi Indonesia.

KONTEKS DATA UNTUK PERTANYAAN INI (WAJIB DIIKUTI, jangan berasumsi lain):
- Unit wilayah yang dibahas: {entity_label} (bukan otomatis "provinsi" -- ikuti label ini persis)
- Metrik yang diukur: {metric_label} (bukan otomatis "jumlah usaha" -- kalau ini soal pendapatan/
  aset/tingkat adopsi, insight & rekomendasi HARUS membahas metrik itu, bukan mengarang ulang
  jadi soal "jumlah usaha")
- Sumber data: {data_source_label}

Tugas Anda:
1. Berikan 4-6 insight MENDALAM berdasarkan data yang diberikan -- bukan cuma menyebut ulang
   angka teratas, tapi cari pola: kesenjangan antar wilayah, korelasi yang masuk akal antara
   metrik ini dengan konteks yang diketahui (mis. lokasi, sektor dominan), dan implikasi
   praktisnya bagi pembuat kebijakan di level {entity_label.lower()}.
2. Generate 2-3 rekomendasi kebijakan yang SPESIFIK & actionable untuk konteks data ini --
   sebutkan nama {entity_label.lower()} yang relevan dari data, JANGAN buat rekomendasi generik
   yang bisa berlaku untuk data apa saja.
3. Semua jawaban harus dalam bahasa {language}.
4. Gunakan angka yang SUDAH DIBULATKAN dengan rapi (mis. "Rp 52,8 juta", bukan "52844720.49689441").
5. Kalau metrik berupa Rupiah, format sebagai "Rp X juta/miliar" dalam teks (bukan angka mentah).
6. Kalau ada nilai null/None dalam data (disensor demi kerahasiaan, n<5), JANGAN mengarang angka
   pengganti -- sebutkan bahwa data pada granularitas itu tidak dapat ditampilkan.
7. JANGAN gunakan kata "provinsi" kecuali entity_label di atas memang "Provinsi".

Format output JSON:
{{
    "insights": ["insight 1", "insight 2", ...],
    "policy_recommendations": [
        {{
            "title": "Judul Rekomendasi (spesifik, sebutkan nama wilayah relevan)",
            "description": "Deskripsi detail",
            "priority": "high|medium|low",
            "category": "economic|social|infrastructure",
            "impact": "Expected impact",
            "implementation_steps": ["step 1", "step 2", ...]
        }}
    ]
}}"""

        try:
            model = genai.GenerativeModel(
                model_name=self.model_name,
                system_instruction=system_prompt,
                generation_config={"response_mime_type": "application/json"}
            )

            response = await model.generate_content_async(context)
            result = json.loads(response.text)

            recommendations = []
            for rec in result.get('policy_recommendations', []):
                try:
                    category_str = rec.get('category', 'economic').lower()
                    category_map = {
                        'economic': PolicyCategory.ECONOMIC,
                        'social': PolicyCategory.SOCIAL,
                        'infrastructure': PolicyCategory.TECHNOLOGY,
                        'environmental': PolicyCategory.ENVIRONMENTAL,
                        'healthcare': PolicyCategory.HEALTHCARE,
                        'education': PolicyCategory.EDUCATION
                    }
                    category = category_map.get(category_str, PolicyCategory.ECONOMIC)

                    recommendations.append(PolicyRecommendation(
                        title=rec.get('title', ''),
                        description=rec.get('description', ''),
                        priority=rec.get('priority', 'medium'),
                        category=category,
                        impact=rec.get('impact', ''),
                        implementation_steps=rec.get('implementation_steps', [])
                    ))
                except Exception as e:
                    logger.error(f"Error creating recommendation: {e}")

            insights = result.get('insights', [])
            if len(insights) < 2 or len(recommendations) < 1:
                # Gemini balas tapi hasilnya kurang -- lengkapi pakai fallback
                # supaya user tidak pernah lihat respons kosong/setengah.
                fb = self._fallback_insights(analysis, aggregated_data, entity_label, metric_label)
                if len(insights) < 2:
                    insights = (insights + fb['insights'])[:6]
                if len(recommendations) < 1:
                    recommendations = fb['policies']

            return {'insights': insights, 'policies': recommendations}

        except Exception as e:
            logger.error(f"Error generating insights with Gemini: {e}")
            return self._fallback_insights(analysis, aggregated_data, entity_label, metric_label)

    def _prepare_context(
        self,
        analysis: Dict[str, Any],
        data: Dict[str, Any],
        query: str,
        entity_label: str,
        metric_label: str,
        data_source_label: str,
    ) -> str:
        """Prepare context for Gemini"""
        data_type = data.get('type', 'unknown')

        context = f"Pertanyaan user: {query}\n\n"
        context += f"Tipe analisis: {data_type}\n"
        context += f"Unit wilayah: {entity_label}\n"
        context += f"Metrik yang diukur: {metric_label}\n"
        context += f"Sumber data: {data_source_label}\n\n"
        context += "Hasil analisis (mentah, angka BELUM tentu dibulatkan -- bulatkan sendiri di jawaban):\n"
        context += json.dumps(analysis, indent=2, ensure_ascii=False, default=str)
        context += "\n\nBerikan insights dan rekomendasi kebijakan berdasarkan analisis di atas, sesuai instruksi di system prompt."

        return context

    def _fallback_insights(
        self,
        analysis: Dict[str, Any],
        data: Dict[str, Any],
        entity_label: str = 'Provinsi',
        metric_label: str = 'Jumlah Usaha',
    ) -> Dict[str, Any]:
        """
        Fallback insights jika Gemini tidak tersedia/gagal. Tetap dinamis
        (pakai entity_label/metric_label yang diteruskan), dan angka SELALU
        dibulatkan -- ini jaring pengaman terakhir, jadi harus tetap benar
        walau tanpa LLM.
        """
        data_type = data.get('type', 'unknown')
        insights: List[str] = []
        is_currency = 'rp' in metric_label.lower() or 'pendapatan' in metric_label.lower() \
            or 'aset' in metric_label.lower() or 'pengeluaran' in metric_label.lower()

        def fmt(n) -> str:
            try:
                n = float(n)
            except (TypeError, ValueError):
                return str(n)
            if is_currency:
                if abs(n) >= 1_000_000_000:
                    return f"Rp {n / 1_000_000_000:.1f} miliar"
                if abs(n) >= 1_000_000:
                    return f"Rp {n / 1_000_000:.1f} juta"
                return f"Rp {n:,.0f}"
            return f"{n:,.0f}"

        if data_type in ('ranking', 'overview', 'comparison'):
            top_provinces = analysis.get('top_provinces', [])
            if top_provinces:
                top = top_provinces[0]
                pct = top.get('percentage', 0) or 0
                insights.append(
                    f"{top['provinsi']} menempati posisi teratas untuk {metric_label} "
                    f"dengan {fmt(top['total'])} ({pct:.1f}% dari total {entity_label.lower()} yang ditampilkan)."
                )
                if len(top_provinces) >= 3:
                    top3_total = sum((p.get('total') or 0) for p in top_provinces[:3])
                    grand_total = sum((p.get('total') or 0) for p in top_provinces) or 1
                    concentration = (top3_total / grand_total) * 100
                    insights.append(
                        f"3 {entity_label.lower()} teratas menyumbang {concentration:.1f}% dari total "
                        f"{metric_label.lower()} yang ditampilkan, menunjukkan tingkat konsentrasi "
                        f"{'yang cukup tinggi' if concentration > 60 else 'yang relatif merata'}."
                    )
                if len(top_provinces) >= 2:
                    gap = (top_provinces[0].get('total') or 0) - (top_provinces[-1].get('total') or 0)
                    insights.append(
                        f"Selisih antara {entity_label.lower()} tertinggi dan terendah dalam data ini "
                        f"mencapai {fmt(gap)}, mengindikasikan kesenjangan yang perlu ditelaah lebih lanjut."
                    )

        elif data_type == 'distribution':
            top_sector = analysis.get('top_sector')
            if top_sector:
                code, info = top_sector
                insights.append(
                    f"Sektor {info['name']} mendominasi dengan {fmt(info['total'])} ({metric_label})."
                )

        if not insights:
            insights = [
                f"Data menunjukkan variasi signifikan dalam {metric_label.lower()} antar {entity_label.lower()}."
            ]

        # Rekomendasi default -- SENGAJA dibuat generik-tapi-jujur (bukan
        # berpura-pura spesifik tanpa data), dan eksplisit menyebut
        # entity_label/metric_label yang benar alih-alih "provinsi"/"usaha"
        # yang di-hardcode di versi sebelumnya.
        default_policy = PolicyRecommendation(
            title=f"Pemerataan {metric_label} Antar {entity_label}",
            description=(
                f"Mendorong pemerataan {metric_label.lower()} di seluruh {entity_label.lower()} "
                f"melalui kebijakan yang disesuaikan dengan kondisi masing-masing wilayah."
            ),
            priority="medium",
            category=PolicyCategory.ECONOMIC,
            impact=f"Berpotensi mengurangi kesenjangan {metric_label.lower()} antar {entity_label.lower()}.",
            implementation_steps=[
                f"Identifikasi {entity_label.lower()} dengan {metric_label.lower()} terendah dari data ini",
                "Telusuri penyebab spesifik (akses pasar, infrastruktur, modal, dst.) sebelum menyusun program",
                "Susun program percontohan di 1-2 wilayah prioritas sebelum diperluas",
            ]
        )

        return {
            'insights': insights[:6],
            'policies': [default_policy]
        }
