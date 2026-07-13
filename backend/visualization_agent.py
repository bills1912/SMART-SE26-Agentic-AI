from typing import Dict, Any, List
from models import VisualizationConfig
from datetime import datetime
import logging
import uuid
import math

logger = logging.getLogger(__name__)

# Color palettes for visualizations
COLORS = {
    'primary': ['#e74c3c', '#ff6b35', '#ff8c42', '#ffad73', '#ffd4a3'],
    'heatmap': ['#fef0d9', '#fdcc8a', '#fc8d59', '#e34a33', '#b30000'],
    'gradient': [
        {'offset': 0, 'color': '#e74c3c'},
        {'offset': 1, 'color': '#ff8c42'}
    ],
    'sectors': [
        '#e74c3c', '#3498db', '#2ecc71', '#f39c12', '#9b59b6',
        '#1abc9c', '#e67e22', '#34495e', '#16a085', '#c0392b',
        '#2980b9', '#27ae60', '#d35400', '#8e44ad', '#17a2b8',
        '#6c757d', '#fd7e14', '#20c997', '#6f42c1', '#dc3545', '#6610f2'
    ]
}

class VisualizationAgent:
    """Agent untuk generate visualisasi data - Supports Basic & Advanced Charts"""
    
    def __init__(self):
        pass
    
    def _generate_unique_id(self, prefix: str) -> str:
        """Helper untuk generate ID unik agar React me-remount komponen"""
        return f"{prefix}_{uuid.uuid4().hex[:8]}"

    def _get_labels(self, analysis: Dict[str, Any]) -> tuple:
        """
        Ambil label entitas & sumber data yang benar (Provinsi/nasional vs
        Kecamatan/Paluta) dari field 'entity_label'/'data_source_label' yang
        (kalau ada) disuntikkan oleh finalizer DS-STAR. Fallback ke label
        nasional lama supaya query lama/cache lama tetap tampil normal.
        """
        entity_label = analysis.get('entity_label') or 'Provinsi'
        source_label = analysis.get('data_source_label') or 'Sensus Ekonomi 2016'
        return entity_label, source_label

    def _get_metric_label(self, analysis: Dict[str, Any], default: str = 'Jumlah Usaha') -> str:
        """
        Label metrik yang SEDANG DIUKUR (bukan entitas wilayahnya) --
        misalnya 'Jumlah Usaha', 'Pendapatan Usaha (Rp)', 'Rata-rata Aset
        Usaha (Rp)', dst. Sebelum ini SEMUA judul chart hardcode 'Jumlah
        Usaha' apa pun metrik yang sebenarnya ditanyakan user (mis. tanya
        soal pendapatan, chart tetap bertuliskan "Jumlah Usaha" padahal
        angkanya rupiah) -- itu penyebab langsung laporan chart yang
        "tidak relevan". Diambil dari field 'metric_label' yang (kalau ada)
        disuntikkan finalizer DS-STAR; fallback ke 'Jumlah Usaha' supaya
        query lama/cache lama tetap tampil seperti sebelumnya.
        """
        return analysis.get('metric_label') or default

    def create_visualizations(
        self, 
        analysis: Dict[str, Any], 
        aggregated_data: Dict[str, Any]
    ) -> List[VisualizationConfig]:
        """Generate MULTIPLE visualizations based on analysis type"""
        
        visualizations = []
        data_type = aggregated_data.get('type', 'unknown')
        
        try:
            # --- 1. BASIC VISUALIZATIONS (LOGIKA LAMA TETAP DIPERTAHANKAN) ---
            if data_type == 'overview':
                visualizations.extend(self._create_overview_viz(analysis, aggregated_data))
            elif data_type == 'ranking':
                visualizations.extend(self._create_ranking_viz(analysis, aggregated_data))
            elif data_type == 'comparison':
                visualizations.extend(self._create_comparison_viz(analysis, aggregated_data))
            elif data_type == 'distribution':
                visualizations.extend(self._create_distribution_viz(analysis, aggregated_data))
            elif data_type == 'province_detail':
                visualizations.extend(self._create_province_detail_viz(analysis, aggregated_data))
            elif data_type == 'sector_analysis':
                visualizations.extend(self._create_sector_analysis_viz(analysis, aggregated_data))
            
            # --- 2. ADVANCED VISUALIZATIONS (FITUR BARU) ---
            
            # Tambahkan Treemap untuk Overview/Distribution (Lebih baik dari Pie Chart untuk data banyak)
            if data_type in ['overview', 'distribution'] and 'distribution_detail' in analysis:
                visualizations.append(self._create_treemap_viz(analysis))

            # Tambahkan Heatmap jika data Comparison/Overview (Melihat pola sektor vs provinsi)
            if data_type in ['overview', 'comparison'] and 'matrix_data' in analysis:
                 visualizations.append(self._create_heatmap_viz(analysis))

            # Tambahkan Radar Chart untuk Province Detail (Profil vs Nasional/Avg)
            if data_type == 'province_detail' and 'lq_data' in analysis:
                visualizations.append(self._create_radar_viz(analysis))

            # --- 3. VISUALISASI KHUSUS PALUTA (indikator riil SE2026) ---
            if analysis.get('entity_type') == 'kecamatan' and 'indicator_rates' in analysis:
                visualizations.extend(self._create_paluta_indicator_viz(analysis))
            if analysis.get('entity_type') == 'kecamatan' and 'skala_usaha_breakdown' in analysis:
                visualizations.append(self._create_skala_usaha_viz(analysis))
            
            logger.info(f"Created {len(visualizations)} visualizations for type: {data_type}")
        except Exception as e:
            logger.error(f"Error creating visualizations: {e}", exc_info=True)
        
        return visualizations
    
    # ==========================================
    # KODE LAMA (DIJAGA AGAR TIDAK HILANG)
    # ==========================================
    
    def _create_overview_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Create comprehensive overview visualizations"""
        visualizations = []
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        
        # 1. Top 10 Provinces Bar Chart
        top_provinces = analysis.get('top_provinces', [])
        if top_provinces:
            provinces = [p['provinsi'] for p in top_provinces]
            values = [p['total'] for p in top_provinces]
            
            viz1 = VisualizationConfig(
                id=self._generate_unique_id("overview_provinces"),
                type="chart",
                title=f"Top 10 {entity_label} dengan {metric_label} Terbanyak",
                config={
                    "title": {"text": f"Top 10 {entity_label} dengan {metric_label} Terbanyak", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                    "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                    "grid": {"left": "3%", "right": "4%", "bottom": "15%", "containLabel": True},
                    "xAxis": {"type": "category", "data": provinces, "axisLabel": {"rotate": 45, "color": "#666", "fontSize": 10}},
                    "yAxis": {"type": "value", "axisLabel": {"color": "#666"}},
                    "series": [{"name": metric_label, "type": "bar", "data": values, "itemStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1, "colorStops": COLORS['gradient']}}, "label": {"show": True, "position": "top", "fontSize": 9}}]
                },
                data={"source": source_label, "type": "province_ranking"}
            )
            visualizations.append(viz1)
        
        # 2. Sector Distribution Pie Chart
        top_sectors = analysis.get('top_sectors', [])
        if top_sectors:
            pie_data = [{"value": s['total'], "name": s['short_name'], "itemStyle": {"color": COLORS['sectors'][i % len(COLORS['sectors'])]}} for i, s in enumerate(top_sectors[:8])]
            all_sectors = analysis.get('all_sectors', [])
            if len(all_sectors) > 8:
                other_total = sum(s['total'] for s in all_sectors[8:])
                pie_data.append({"value": other_total, "name": "Sektor Lainnya", "itemStyle": {"color": "#95a5a6"}})
            
            viz2 = VisualizationConfig(
                id=self._generate_unique_id("overview_sectors"),
                type="chart",
                title="Distribusi Usaha per Sektor Ekonomi",
                config={
                    "title": {"text": "Distribusi Usaha per Sektor Ekonomi", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                    "tooltip": {"trigger": "item", "formatter": "{b}: {c:,} ({d}%)"},
                    "legend": {"orient": "vertical", "left": "left", "top": "middle", "textStyle": {"fontSize": 10}},
                    "series": [{"name": metric_label, "type": "pie", "radius": ["35%", "65%"], "center": ["60%", "50%"], "label": {"show": True, "formatter": "{d}%", "fontSize": 10}, "data": pie_data}]
                },
                data={"source": source_label, "type": "sector_distribution"}
            )
            visualizations.append(viz2)
        
        # 3. Horizontal Bar Chart for All Provinces
        all_provinces = analysis.get('all_provinces', [])
        if len(all_provinces) > 10:
            provinces = [p['provinsi'] for p in all_provinces[:20]]
            values = [p['total'] for p in all_provinces[:20]]
            
            viz3 = VisualizationConfig(
                id=self._generate_unique_id("overview_all_provinces"),
                type="chart",
                title=f"Perbandingan {metric_label} Antar {entity_label} (Top 20)",
                config={
                    "title": {"text": f"Perbandingan {metric_label} Antar {entity_label} (Top 20)", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                    "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                    "grid": {"left": "20%", "right": "10%", "bottom": "5%", "containLabel": True},
                    "xAxis": {"type": "value"},
                    "yAxis": {"type": "category", "data": list(reversed(provinces)), "axisLabel": {"fontSize": 10}},
                    "series": [{"name": metric_label, "type": "bar", "data": list(reversed(values)), "itemStyle": {"color": "#3498db"}, "label": {"show": True, "position": "right", "fontSize": 9}}]
                },
                data={"source": source_label, "type": "province_comparison"}
            )
            visualizations.append(viz3)
        
        return visualizations
    
    def _create_ranking_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Visualisasi ranking provinsi - 2-3 charts"""
        visualizations = []
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        ranked_data = data.get('data', [])[:10]
        
        provinces = [item.get('provinsi', '') for item in ranked_data]
        values = [item.get('filtered_total', item.get('total', 0)) for item in ranked_data]
        
        # 1. Vertical Bar Chart
        viz1 = VisualizationConfig(
            id=self._generate_unique_id("ranking_bar"),
            type="chart",
            title=f"Top 10 {entity_label} Berdasarkan {metric_label}",
            config={
                "title": {"text": f"Top 10 {entity_label} Berdasarkan {metric_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 18, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "xAxis": {"type": "category", "data": provinces, "axisLabel": {"rotate": 45, "color": "#666", "fontSize": 11}},
                "yAxis": {"type": "value", "axisLabel": {"color": "#666"}},
                "series": [{"name": metric_label, "type": "bar", "data": values, "itemStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1, "colorStops": COLORS['gradient']}}, "label": {"show": True, "position": "top", "fontSize": 10}}]
            },
            data={"source": source_label, "provinces": provinces}
        )
        visualizations.append(viz1)
        
        # 2. Horizontal Bar
        viz2 = VisualizationConfig(
            id=self._generate_unique_id("ranking_hbar"),
            type="chart",
            title=f"Ranking {entity_label} (Horizontal)",
            config={
                "title": {"text": f"Ranking {entity_label} Berdasarkan {metric_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "grid": {"left": "20%", "right": "10%", "bottom": "5%", "containLabel": True},
                "xAxis": {"type": "value"},
                "yAxis": {"type": "category", "data": list(reversed(provinces)), "axisLabel": {"fontSize": 11}},
                "series": [{"name": metric_label, "type": "bar", "data": list(reversed(values)), "itemStyle": {"color": "#3498db"}, "label": {"show": True, "position": "right", "fontSize": 10}}]
            },
            data={"source": source_label}
        )
        visualizations.append(viz2)
        
        # 3. Pie chart showing concentration
        if len(ranked_data) >= 3:
            top3_total = sum(values[:3])
            total_all = analysis.get('total_usaha', sum(values))
            other_total = total_all - top3_total if total_all > top3_total else 0
            
            pie_data = [{"value": values[i], "name": provinces[i], "itemStyle": {"color": COLORS['sectors'][i]}} for i in range(min(3, len(provinces)))]
            if other_total > 0:
                pie_data.append({"value": other_total, "name": f"{entity_label} Lainnya", "itemStyle": {"color": "#95a5a6"}})
            
            viz3 = VisualizationConfig(
                id=self._generate_unique_id("ranking_pie"),
                type="chart",
                title=f"Konsentrasi Usaha Top 3 {entity_label}",
                config={
                    "title": {"text": f"Konsentrasi Usaha: Top 3 vs {entity_label} Lainnya", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                    "tooltip": {"trigger": "item", "formatter": "{b}: {c:,} ({d}%)"},
                    "legend": {"orient": "vertical", "left": "left", "top": "middle"},
                    "series": [{"name": metric_label, "type": "pie", "radius": ["40%", "70%"], "center": ["60%", "50%"], "label": {"show": True, "formatter": "{d}%"}, "data": pie_data}]
                },
                data={"source": source_label}
            )
            visualizations.append(viz3)
        
        return visualizations
    
    def _create_comparison_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Visualisasi perbandingan provinsi - 2 charts"""
        visualizations = []
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        comparison_data = data.get('data', [])
        
        provinces = [item.get('provinsi', '') for item in comparison_data]
        values = [item.get('total', 0) for item in comparison_data]
        
        # 1. Bar Chart
        viz1 = VisualizationConfig(
            id=self._generate_unique_id("comparison_bar"),
            type="chart",
            title=f"Perbandingan {metric_label} Antar {entity_label}",
            config={
                "title": {"text": f"Perbandingan {metric_label} Antar {entity_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 18, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "xAxis": {"type": "category", "data": provinces, "axisLabel": {"rotate": 45, "color": "#666", "fontSize": 10}},
                "yAxis": {"type": "value", "axisLabel": {"color": "#666"}},
                "series": [{"name": metric_label, "type": "bar", "data": [{"value": v, "itemStyle": {"color": COLORS['sectors'][i % len(COLORS['sectors'])]}} for i, v in enumerate(values)], "label": {"show": True, "position": "top", "fontSize": 10}}]
            },
            data={"source": source_label}
        )
        visualizations.append(viz1)
        
        # 2. Line Chart with Area
        viz2 = VisualizationConfig(
            id=self._generate_unique_id("comparison_line"),
            type="chart",
            title=f"Tren {metric_label} Antar {entity_label}",
            config={
                "title": {"text": "Perbandingan Jumlah Usaha", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 18, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis"},
                "xAxis": {"type": "category", "data": provinces, "axisLabel": {"rotate": 45, "color": "#666", "fontSize": 10}},
                "yAxis": {"type": "value", "axisLabel": {"color": "#666"}},
                "series": [{"name": metric_label, "type": "line", "data": values, "smooth": True, "itemStyle": {"color": "#e74c3c"}, "areaStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1, "colorStops": [{"offset": 0, "color": "rgba(231, 76, 60, 0.3)"}, {"offset": 1, "color": "rgba(231, 76, 60, 0.05)"}]}}, "label": {"show": True, "position": "top", "fontSize": 9}}]
            },
            data={"source": source_label}
        )
        visualizations.append(viz2)
        
        return visualizations
    
    def _create_distribution_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Visualisasi distribusi sektor - 2-3 charts"""
        visualizations = []
        _, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        distribution_detail = analysis.get('distribution_detail', [])
        
        if not distribution_detail:
            return visualizations
        
        # 1. Pie chart
        pie_data = [{"value": item['total'], "name": item['short_name'], "itemStyle": {"color": COLORS['sectors'][i % len(COLORS['sectors'])]}} for i, item in enumerate(distribution_detail[:10])]
        if len(distribution_detail) > 10:
            other_total = sum(item['total'] for item in distribution_detail[10:])
            pie_data.append({"value": other_total, "name": "Lainnya", "itemStyle": {"color": "#95a5a6"}})
        
        viz1 = VisualizationConfig(
            id=self._generate_unique_id("distribution_pie"),
            type="chart",
            title="Distribusi Usaha Per Sektor",
            config={
                "title": {"text": "Distribusi Usaha Per Sektor", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 18, "fontWeight": "bold"}},
                "tooltip": {"trigger": "item", "formatter": "{b}: {c:,} ({d}%)"},
                "legend": {"orient": "vertical", "left": "left", "top": "middle", "textStyle": {"fontSize": 10}},
                "series": [{"name": metric_label, "type": "pie", "radius": ["40%", "70%"], "avoidLabelOverlap": False, "label": {"show": True, "formatter": "{d}%", "fontSize": 11}, "emphasis": {"label": {"show": True, "fontSize": 14, "fontWeight": "bold"}}, "data": pie_data}]
            },
            data={"source": source_label}
        )
        visualizations.append(viz1)
        
        # 2. Horizontal Bar Chart
        sectors = [item['short_name'] for item in distribution_detail[:15]]
        values = [item['total'] for item in distribution_detail[:15]]
        
        viz2 = VisualizationConfig(
            id=self._generate_unique_id("distribution_bar"),
            type="chart",
            title="Jumlah Usaha per Sektor (Bar Chart)",
            config={
                "title": {"text": "Jumlah Usaha per Sektor", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "grid": {"left": "25%", "right": "10%", "bottom": "5%", "containLabel": True},
                "xAxis": {"type": "value"},
                "yAxis": {"type": "category", "data": list(reversed(sectors)), "axisLabel": {"fontSize": 10}},
                "series": [{"name": metric_label, "type": "bar", "data": list(reversed(values)), "itemStyle": {"color": "#3498db"}, "label": {"show": True, "position": "right", "fontSize": 9}}]
            },
            data={"source": source_label}
        )
        visualizations.append(viz2)
        
        return visualizations
    
    def _create_province_detail_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Visualisasi detail provinsi - 2 charts"""
        visualizations = []
        
        provinsi = analysis.get('provinsi', data.get('provinsi', 'Unknown'))
        _, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        all_sectors = analysis.get('all_sectors', [])
        
        if not all_sectors:
            return visualizations
        
        # 1. Pie chart
        pie_data = [{"value": s['total'], "name": s.get('short_name', s.get('name', '')[:15]), "itemStyle": {"color": COLORS['sectors'][i % len(COLORS['sectors'])]}} for i, s in enumerate(all_sectors[:10]) if s['total'] > 0]
        if len(all_sectors) > 10:
            other_total = sum(s['total'] for s in all_sectors[10:] if s['total'] > 0)
            if other_total > 0:
                pie_data.append({"value": other_total, "name": "Lainnya", "itemStyle": {"color": "#95a5a6"}})
        
        viz1 = VisualizationConfig(
            id=self._generate_unique_id("province_pie"),
            type="chart",
            title=f"Distribusi Sektor di {provinsi}",
            config={
                "title": {"text": f"Distribusi Sektor di {provinsi}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "item", "formatter": "{b}: {c:,} ({d}%)"},
                "legend": {"orient": "vertical", "left": "left", "top": "middle", "textStyle": {"fontSize": 10}},
                "series": [{"name": metric_label, "type": "pie", "radius": ["35%", "65%"], "center": ["60%", "50%"], "label": {"show": True, "formatter": "{d}%", "fontSize": 10}, "data": pie_data}]
            },
            data={"source": source_label, "provinsi": provinsi}
        )
        visualizations.append(viz1)
        
        # 2. Horizontal Bar chart
        sectors = [s.get('short_name', s.get('name', '')[:15]) for s in all_sectors if s['total'] > 0]
        values = [s['total'] for s in all_sectors if s['total'] > 0]
        
        viz2 = VisualizationConfig(
            id=self._generate_unique_id("province_bar"),
            type="chart",
            title=f"Jumlah Usaha per Sektor di {provinsi}",
            config={
                "title": {"text": f"Jumlah Usaha per Sektor di {provinsi}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "grid": {"left": "25%", "right": "10%", "bottom": "5%", "containLabel": True},
                "xAxis": {"type": "value"},
                "yAxis": {"type": "category", "data": list(reversed(sectors)), "axisLabel": {"fontSize": 9}},
                "series": [{"name": metric_label, "type": "bar", "data": list(reversed(values)), "itemStyle": {"color": "#3498db"}, "label": {"show": True, "position": "right", "fontSize": 9}}]
            },
            data={"source": source_label, "provinsi": provinsi}
        )
        visualizations.append(viz2)
        
        return visualizations
    
    def _create_sector_analysis_viz(self, analysis: Dict[str, Any], data: Dict[str, Any]) -> List[VisualizationConfig]:
        """Visualisasi analisis sektor - 2 charts"""
        visualizations = []
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        
        all_provinces = analysis.get('all_provinces', [])
        sector_names = analysis.get('sector_names', [])
        
        if not all_provinces:
            return visualizations
        
        sector_title = ', '.join(sector_names[:2]) if sector_names else 'Sektor'
        
        # 1. Bar chart
        provinces = [p['provinsi'] for p in all_provinces[:15]]
        values = [p['total'] for p in all_provinces[:15]]
        
        viz1 = VisualizationConfig(
            id=self._generate_unique_id("sector_bar"),
            type="chart",
            title=f"Distribusi {sector_title} per {entity_label}",
            config={
                "title": {"text": f"Distribusi Sektor {sector_title} per {entity_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "grid": {"left": "3%", "right": "4%", "bottom": "15%", "containLabel": True},
                "xAxis": {"type": "category", "data": provinces, "axisLabel": {"rotate": 45, "color": "#666", "fontSize": 10}},
                "yAxis": {"type": "value", "axisLabel": {"color": "#666"}},
                "series": [{"name": metric_label, "type": "bar", "data": values, "itemStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1, "colorStops": COLORS['gradient']}}, "label": {"show": True, "position": "top", "fontSize": 9}}]
            },
            data={"source": source_label, "sectors": sector_names}
        )
        visualizations.append(viz1)
        
        # 2. Pie chart
        pie_data = [{"value": p['total'], "name": p['provinsi'], "itemStyle": {"color": COLORS['sectors'][i % len(COLORS['sectors'])]}} for i, p in enumerate(all_provinces[:8])]
        if len(all_provinces) > 8:
            other_total = sum(p['total'] for p in all_provinces[8:])
            pie_data.append({"value": other_total, "name": f"{entity_label} Lainnya", "itemStyle": {"color": "#95a5a6"}})
        
        viz2 = VisualizationConfig(
            id=self._generate_unique_id("sector_pie"),
            type="chart",
            title=f"Proporsi {sector_title} Antar {entity_label}",
            config={
                "title": {"text": f"Proporsi Sektor {sector_title} Antar {entity_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "item", "formatter": "{b}: {c:,} ({d}%)"},
                "legend": {"orient": "vertical", "left": "left", "top": "middle", "textStyle": {"fontSize": 10}},
                "series": [{"name": metric_label, "type": "pie", "radius": ["35%", "65%"], "center": ["60%", "50%"], "label": {"show": True, "formatter": "{d}%", "fontSize": 10}, "data": pie_data}]
            },
            data={"source": source_label, "sectors": sector_names}
        )
        visualizations.append(viz2)
        
        return visualizations

    # ==========================================
    # KODE BARU (ADVANCED CHARTS)
    # ==========================================

    def _create_treemap_viz(self, analysis: Dict[str, Any]) -> VisualizationConfig:
        """Create Treemap Visualization for hierarchical view of sectors"""
        data = analysis.get('distribution_detail', [])
        _, source_label = self._get_labels(analysis)
        
        # Format data for ECharts Treemap
        tree_data = []
        for item in data:
            tree_data.append({
                "name": item.get('short_name', item.get('name', 'Unknown')),
                "value": item.get('total', 0),
                "itemStyle": {"color": COLORS['sectors'][len(tree_data) % len(COLORS['sectors'])]}
            })
            
        return VisualizationConfig(
            id=self._generate_unique_id("advanced_treemap"),
            type="chart",
            title="Peta Komposisi Sektor Ekonomi (Treemap)",
            config={
                "title": {"text": "Komposisi Sektor Ekonomi", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 14}},
                "tooltip": {"formatter": "{b}: {c} usaha"},
                "series": [{
                    "type": "treemap",
                    "data": tree_data,
                    "breadcrumb": {"show": False},
                    "label": {"show": True, "formatter": "{b}\n{c}"},
                    "itemStyle": {"borderColor": "#fff"}
                }]
            },
            data={"source": source_label}
        )

    def _create_heatmap_viz(self, analysis: Dict[str, Any]) -> VisualizationConfig:
        """Create Heatmap: Provinces/Kecamatan (Y) vs Top Sectors (X)"""
        matrix = analysis.get('matrix_data', {})
        provinces = matrix.get('provinces', [])
        sectors = matrix.get('sectors', [])
        values = matrix.get('values', []) # Format: [[sector_idx, prov_idx, value], ...]
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        
        return VisualizationConfig(
            id=self._generate_unique_id("advanced_heatmap"),
            type="chart",
            title="Peta Intensitas Usaha (Heatmap)",
            config={
                "title": {"text": f"Intensitas Usaha: {entity_label} vs Sektor", "left": "center", "textStyle": {"fontSize": 14}},
                "tooltip": {"position": "top"},
                "grid": {"height": "70%", "top": "10%"},
                "xAxis": {"type": "category", "data": sectors, "splitArea": {"show": True}, "axisLabel": {"rotate": 45, "interval": 0, "fontSize": 9}},
                "yAxis": {"type": "category", "data": provinces, "splitArea": {"show": True}, "axisLabel": {"fontSize": 10}},
                "visualMap": {
                    "min": 0,
                    "max": max([v[2] for v in values]) if values else 1000,
                    "calculable": True,
                    "orient": "horizontal",
                    "left": "center",
                    "bottom": "0%",
                    "inRange": {"color": COLORS['heatmap']}
                },
                "series": [{
                    "name": metric_label,
                    "type": "heatmap",
                    "data": values,
                    "label": {"show": False},
                    "emphasis": {"itemStyle": {"shadowBlur": 10, "shadowColor": "rgba(0, 0, 0, 0.5)"}}
                }]
            },
            data={"source": source_label}
        )

    def _create_radar_viz(self, analysis: Dict[str, Any]) -> VisualizationConfig:
        """Create Radar Chart: Province/Kecamatan Specialization vs Average"""
        lq_data = analysis.get('lq_data', [])
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)
        
        indicators = []
        lq_values = []
        
        # Ambil top 6 sektor berdasarkan LQ tertinggi
        sorted_lq = sorted(lq_data, key=lambda x: x['lq'], reverse=True)[:6]
        
        max_val = 0
        for item in sorted_lq:
            val = item['lq']
            if val > max_val: max_val = val
            indicators.append({"name": item['short_name'], "max": math.ceil(val) + 1})
            lq_values.append(val)
            
        return VisualizationConfig(
            id=self._generate_unique_id("advanced_radar"),
            type="chart",
            title="Profil Keunggulan Daerah (Location Quotient)",
            config={
                "title": {"text": "Keunggulan Komparatif (LQ > 1 = Unggul)", "left": "center", "textStyle": {"fontSize": 14, "color": "#e74c3c"}},
                "tooltip": {},
                "radar": {
                    "indicator": indicators,
                    "shape": "circle",
                    "splitNumber": 5,
                    "axisName": {"color": "#333"}
                },
                "series": [{
                    "name": "Location Quotient",
                    "type": "radar",
                    "data": [
                        {
                            "value": lq_values,
                            "name": analysis.get('provinsi', entity_label),
                            "areaStyle": {"color": "rgba(231, 76, 60, 0.5)"},
                            "lineStyle": {"color": "#e74c3c"}
                        }
                    ]
                }]
            },
            data={"source": source_label}
        )

    # ==========================================
    # VISUALISASI KHUSUS DATA PALUTA (SE2026 riil)
    # ==========================================
    # Indikator seperti kepemilikan NIB, adopsi digital, sertifikasi halal,
    # dst. secara alami berbentuk RATE/PERSENTASE (0-100%), bukan ranking
    # antar wilayah -- makanya dirender sebagai gauge, bukan bar/pie seperti
    # visualisasi provinsi di atas.

    def _create_paluta_indicator_viz(self, analysis: Dict[str, Any]) -> List[VisualizationConfig]:
        """
        Gauge chart per indikator adopsi (NIB, digital, internet, halal,
        KDKMP, dst). Diharapkan analysis['indicator_rates'] berbentuk:
        [{"indicator": "Kepemilikan NIB", "percentage": 62.5,
          "count": 120, "total": 192, "suppressed": false}, ...]
        """
        visualizations = []
        rates = analysis.get('indicator_rates', [])
        _, source_label = self._get_labels(analysis)

        # Dibatasi 3 (sebelumnya 6): setiap kartu visualisasi memicu
        # pemanggilan POST /chat TERPISAH dari ChartNarrativeWidget di Flutter
        # (untuk narasi AI di bawah chart) -- 6 kartu = 6 request penuh
        # pipeline DS-STAR SEKALIGUS, yang terbukti membebani backend sampai
        # 502. Dibatasi ke 3 indikator paling relevan (diambil dari urutan
        # yang sudah diminta di prompt finalizer, biasanya yang paling
        # relevan dgn pertanyaan disebut duluan oleh LLM).
        for i, item in enumerate(rates[:3]):
            name = item.get('indicator', f'Indikator {i+1}')
            pct = item.get('percentage')
            suppressed = item.get('suppressed', False) or pct is None

            if suppressed:
                # Jangan render gauge dgn angka palsu -- tampilkan gauge kosong
                # dgn label yang jujur, sesuai aturan privasi finalizer.
                pct = 0
                subtitle = "Data disensor demi kerahasiaan (n<5)"
            else:
                subtitle = f"{item.get('count', '?')} dari {item.get('total', '?')} usaha"

            color = COLORS['sectors'][i % len(COLORS['sectors'])]
            viz = VisualizationConfig(
                id=self._generate_unique_id(f"paluta_gauge_{i}"),
                type="chart",
                title=f"Tingkat {name}",
                config={
                    "title": {"text": f"Tingkat {name}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 14, "fontWeight": "bold"}},
                    "series": [{
                        "type": "gauge",
                        "startAngle": 210,
                        "endAngle": -30,
                        "min": 0,
                        "max": 100,
                        "progress": {"show": True, "width": 14, "itemStyle": {"color": color}},
                        "axisLine": {"lineStyle": {"width": 14}},
                        "pointer": {"show": False},
                        "axisTick": {"show": False},
                        "splitLine": {"show": False},
                        "axisLabel": {"show": False},
                        "anchor": {"show": False},
                        "title": {"show": False},
                        "detail": {
                            "valueAnimation": True,
                            "formatter": "{value}%",
                            "fontSize": 22,
                            "fontWeight": "bold",
                            "color": color,
                            "offsetCenter": [0, "0%"]
                        },
                        "data": [{"value": round(pct, 1) if not suppressed else 0, "name": subtitle}]
                    }]
                },
                data={"source": source_label, "suppressed": suppressed, "subtitle": subtitle}
            )
            visualizations.append(viz)

        return visualizations

    def _create_skala_usaha_viz(self, analysis: Dict[str, Any]) -> VisualizationConfig:
        """
        Stacked/grouped bar untuk distribusi skala usaha (mikro/kecil/
        menengah) per kecamatan. Diharapkan
        analysis['skala_usaha_breakdown'] berbentuk:
        [{"kecamatan": "PORTIBI", "mikro": 80, "kecil": 12, "menengah": 2}, ...]
        """
        breakdown = analysis.get('skala_usaha_breakdown', [])
        entity_label, source_label = self._get_labels(analysis)
        metric_label = self._get_metric_label(analysis)

        kec_names = [b.get('kecamatan', b.get('provinsi', '')) for b in breakdown]
        scale_keys = [k for k in (breakdown[0].keys() if breakdown else [])
                      if k not in ('kecamatan', 'provinsi')]
        scale_colors = {k: COLORS['sectors'][i % len(COLORS['sectors'])] for i, k in enumerate(scale_keys)}

        series = [
            {
                "name": k.replace('_', ' ').title(),
                "type": "bar",
                "stack": "skala",
                "data": [b.get(k, 0) for b in breakdown],
                "itemStyle": {"color": scale_colors[k]},
            }
            for k in scale_keys
        ]

        return VisualizationConfig(
            id=self._generate_unique_id("paluta_skala_usaha"),
            type="chart",
            title=f"Distribusi Skala Usaha per {entity_label}",
            config={
                "title": {"text": f"Distribusi Skala Usaha per {entity_label}", "left": "center", "textStyle": {"color": "#e74c3c", "fontSize": 16, "fontWeight": "bold"}},
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                "legend": {"top": "bottom"},
                "grid": {"left": "3%", "right": "4%", "bottom": "15%", "containLabel": True},
                "xAxis": {"type": "category", "data": kec_names, "axisLabel": {"rotate": 30, "fontSize": 10}},
                "yAxis": {"type": "value"},
                "series": series,
            },
            data={"source": source_label}
        )