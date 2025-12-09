# -*- coding: utf-8 -*-
"""
-----------------------------------------------------------------------------
-----------------------------------------------------------------------------
-- Equipo Cumplimiento
-----------------------------------------------------------------------------
-- Fecha Creación: 20251203
-- Última Fecha Modificación: 20251203
-- Autores: rgarzon
-- Últimos Autores: rgarzon
-- Descripción: Script de ejecución de los ETLs
-----------------------------------------------------------------------------
-----------------------------------------------------------------------------
"""
from orquestador2.step import Step
from datetime import timedelta
import pkg_resources
import os
import pandas as pd
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
from matplotlib.colors import Normalize
from matplotlib.backends.backend_pdf import PdfPages
from sklearn.decomposition import PCA
from sklearn.tree import plot_tree


class IsolationForestStep(Step):
    """
    Aplica un insolation forest tipo de transacción, con algunas variables, para identificar
    montos fuera de perfil en la ventana reciente.
    """

    @staticmethod
    def obtener_ruta():
        return pkg_resources.resource_filename(__name__, "static")

    def ejecutar(self):
        self.evaluar_isolation_forest()

    def evaluar_isolation_forest(self):

        ih = self.getHelper()
        self.sp = self.getSparky()

        query_pershing = """
        SELECT
            CAST(COALESCE(cuenta_oyd, 0) AS BIGINT)       AS codigo_oyd,
            UPPER(TRIM(tipo_transaccion))                 AS tipo_transaccion,
            CAST(activity_amount AS DOUBLE)               AS monto_hist,
            activity_date                                 AS fecha
        FROM proceso_cumplimiento.rgarzon_prueba_pershing
        WHERE activity_amount IS NOT NULL
          AND tipo_transaccion IS NOT NULL
        """
        query_global = """
        SELECT
            _c0                                     AS id_registro,
            UPPER(TRIM(detalle))                 AS tipo_transaccion,
            CAST(COALESCE(valorcr,0) - COALESCE(valordb,0) AS DOUBLE) AS monto_actual,
            CAST(COALESCE(valorcr,0) AS DOUBLE)  AS valorcr,
            CAST(COALESCE(valordb,0) AS DOUBLE)  AS valordb,
            fecha,
            banco,
            archivoorigen AS archivo_origen
        FROM proceso_cumplimiento.rgarzon_prueba_global
        WHERE detalle IS NOT NULL
        """

        df_hist = ih.obtener_dataframe(query_pershing)
        df_actual = ih.obtener_dataframe(query_global)

        print("=" * 100)
        print("ANÁLISIS CON ISOLATION FOREST - DETECCIÓN SUPERVISADA/ANOMALÍA PROBABILÍSTICA")
        print("=" * 100)

        resultados_if_por_tipo = []
        transacciones_if = []

        CLASIF_ATIPICO = "ATÍPICO"
        CLASIF_NORMAL = "NORMAL"

        CONTAMINACION_DEFAULT = 0.10
        contaminacion_por_tipo = {
            "ACH RECIBIDO": 0.05,
            "ACH ENVIADO": 0.08,
            "TRANSFERENCIA RECIBIDO": 0.07,
            "TRANSFERENCIA ENVIADO": 0.07,
        }

        def obtener_contaminacion_tipo(tipo):
            return contaminacion_por_tipo.get(tipo, CONTAMINACION_DEFAULT)

        mapeo_transacciones = {
            "ACH RECIBIDOS": "ACH RECIBIDOS",
            "ACH ENVIADOS": "ACH ENVIADOS",
            "TRANSFERENCIA RECIBIDA": "TRANSFERENCIA RECIBIDA",
            "TRANSFERENCIA ENVIADA": "TRANSFERENCIA ENVIADA",
        }
        mapeo_transacciones = {k: v.upper() for k, v in mapeo_transacciones.items()}

        print("\n" + "=" * 100)
        print("PASO 1: CREACIÓN DE FEATURES PARA ISOLATION FOREST")
        print("=" * 100)

        def crear_features(df, tipo_col, valor_col):
            df = df.copy()
            if "fecha" in df.columns:
                df["fecha"] = pd.to_datetime(df["fecha"])
            else:
                posibles = ["activity_date", "ActivityDate", "fecha_operacion", "Fecha", "date"]
                fecha_col = next((c for c in posibles if c in df.columns), None)
                if fecha_col is None:
                    raise KeyError("No se encontró columna de fecha.")
                df["fecha"] = pd.to_datetime(df[fecha_col])

            if "banco" not in df.columns:
                posibles = ["bank", "Banco", "entidad", "financial_institution"]
                banco_col = next((c for c in posibles if c in df.columns), None)
                df["banco"] = df[banco_col] if banco_col else "Banco_Desconocido"
            df["banco"] = df["banco"].fillna("Banco_Desconocido").astype(str)

            df["monto"] = pd.to_numeric(df[valor_col], errors="coerce").fillna(0.0)
            df["dia_semana"] = df["fecha"].dt.dayofweek
            df = df.sort_values("fecha").reset_index(drop=True)
            df["frecuencia_ultima_semana"] = 0

            for idx in df.index:
                fecha_actual = df.loc[idx, "fecha"]
                mask = (df["fecha"] >= fecha_actual - timedelta(days=7)) & (df["fecha"] < fecha_actual)
                mask &= df[tipo_col] == df.loc[idx, tipo_col]
                df.loc[idx, "frecuencia_ultima_semana"] = int(mask.sum())

            df["banco_encoded"] = pd.Categorical(df["banco"]).codes
            if "codigo_oyd" in df.columns:
                df["contrapartida_encoded"] = (
                    pd.to_numeric(df["codigo_oyd"], errors="coerce")
                    .fillna(0)
                    .astype(float)
                )
            else:
                df["contrapartida_encoded"] = 0.0

            df["percentil_monto"] = 0.0
            for tipo in df[tipo_col].dropna().unique():
                mask = df[tipo_col] == tipo
                df.loc[mask, "percentil_monto"] = df.loc[mask, "monto"].rank(pct=True)

            return df

        feature_cols = [
            "monto",
            "dia_semana",
            "frecuencia_ultima_semana",
            "banco_encoded",
            "contrapartida_encoded",
            "percentil_monto",
        ]

        pershing = df_hist.rename(columns={'monto_hist': 'activity_amount'})
        Global = df_actual.copy()
        if "detalle" not in Global.columns:
            Global["detalle"] = Global["tipo_transaccion"]
        Global["detalle"] = Global["detalle"].astype(str).str.upper()

        pershing_features = crear_features(pershing, "tipo_transaccion", "activity_amount").reset_index(drop=True)

        print("✓ Features creadas para Pershing (baseline normal)")
        print(f"  • Total transacciones: {len(pershing_features)}")
        print(f"  • Features utilizadas: {', '.join(feature_cols)}")

        print("\n" + "=" * 100)
        print("PASO 2: ENTRENAMIENTO ISOLATION FOREST POR TIPO")
        print("=" * 100)

        modelos_if = {}
        scalers = {}
        score_bounds = {}
        score_thresholds = {}

        for tipo_pershing, _ in mapeo_transacciones.items():
            print(pershing_features["tipo_transaccion"])
            print(tipo_pershing)
            subset = pershing_features[pershing_features["tipo_transaccion"] == tipo_pershing].copy()
            print(f"\n{'─' * 100}")
            print(f"ENTRENANDO ISOLATION FOREST: {tipo_pershing} ({len(subset)} transacciones)")
            print(f"{'─' * 100}")

            if len(subset) < 15:
                print("⚠️ Datos insuficientes. Modelo no entrenado.")
                continue

            X = subset[feature_cols].fillna(0).values
            scaler = StandardScaler()
            X_scaled = scaler.fit_transform(X)

            contaminacion_tipo = obtener_contaminacion_tipo(tipo_pershing)
            iso = IsolationForest(
                n_estimators=300,
                max_samples="auto",
                contamination=contaminacion_tipo,
                random_state=42,
                bootstrap=True,
            )
            iso.fit(X_scaled)

            decision_scores = iso.decision_function(X_scaled)
            min_s, max_s = decision_scores.min(), decision_scores.max()
            threshold_score = np.quantile(decision_scores, contaminacion_tipo)

            modelos_if[tipo_pershing] = iso
            scalers[tipo_pershing] = scaler
            score_bounds[tipo_pershing] = (min_s, max_s)
            score_thresholds[tipo_pershing] = float(threshold_score)

            print("✓ Modelo entrenado")
            print(f"  • Factor de contaminación: {contaminacion_tipo:.2%}")
            print(f"  • Rango decision_function: [{min_s:.4f}, {max_s:.4f}]")
            print(f"  • Umbral score (percentil {contaminacion_tipo:.0%}): {threshold_score:.4f}")

        print("\n" + "=" * 100)
        print("PASO 3: CLASIFICACIÓN GLOBAL CON ISOLATION FOREST")
        print("=" * 100)

        for tipo_pershing, tipo_global in mapeo_transacciones.items():
            if tipo_pershing not in modelos_if:
                continue

            if "RECIBIDO" in tipo_pershing:
                df_global = Global[Global["detalle"] == tipo_global].copy().reset_index(drop=True)
                valor_col = "valorcr"
            else:
                df_global = Global[Global["detalle"] == tipo_global].copy().reset_index(drop=True)
                valor_col = "valordb"

            print(f"\n{'═' * 100}")
            print(f"ANALIZANDO: {tipo_pershing} ({len(df_global)} transacciones en Global)")
            print(f"{'═' * 100}")

            if df_global.empty:
                print("⚠️ No hay datos para este tipo.")
                continue

            global_features = crear_features(df_global, "detalle", valor_col).reset_index(drop=True)
            X_global = global_features[feature_cols].fillna(0).values
            X_scaled = scalers[tipo_pershing].transform(X_global)

            iso = modelos_if[tipo_pershing]
            scores = iso.decision_function(X_scaled)
            min_s, max_s = score_bounds[tipo_pershing]
            if np.isclose(max_s, min_s):
                probabilidades = np.ones_like(scores)
            else:
                probabilidades = np.clip((scores - min_s) / (max_s - min_s), 0, 1)

            score_threshold = score_thresholds[tipo_pershing]
            contaminacion_tipo = obtener_contaminacion_tipo(tipo_pershing)
            mask_muy_alta = scores <= score_threshold
            n_muy_alta = int(mask_muy_alta.sum())
            n_total = len(df_global)
            n_normal = n_total - n_muy_alta

            print("📊 RESUMEN:")
            print(
                f"   • NORMALES (score > {score_threshold:.4f}): {n_normal:>4} ({(n_normal/n_total*100):>5.2f}%)"
            )
            print(
                f"   • ATÍPICOS (score ≤ {score_threshold:.4f}): {n_muy_alta:>4} ({(n_muy_alta/n_total*100):>5.2f}%)"
            )
            print(f"   • Contaminación objetivo: {contaminacion_tipo:.2%}")

            if n_muy_alta > 0:
                print("\n🚨 TOP 5 ATÍPICOS")
                idx_muy_alta = np.where(mask_muy_alta)[0]
                idx_sorted = idx_muy_alta[np.argsort(scores[idx_muy_alta])[:5]]
                for i, idx in enumerate(idx_sorted, 1):
                    fila_top = global_features.iloc[idx]
                    monto = float(fila_top["monto"])
                    prob = probabilidades[idx]
                    print(
                        f"   {i}. ${monto:>12,.2f} | Prob Normal: {prob:.1%} | Score: {scores[idx]:.4f}"
                    )

            clasificaciones = np.where(mask_muy_alta, CLASIF_ATIPICO, CLASIF_NORMAL)
            df_global_resultados = df_global.copy()
            df_global_resultados["Tipo_Transaccion"] = tipo_pershing
            df_global_resultados["Clasificacion"] = clasificaciones
            df_global_resultados["Probabilidad_Normal"] = probabilidades.astype(float)
            df_global_resultados["Probabilidad_Anomalia"] = (1 - probabilidades).astype(float)
            df_global_resultados["Score_IF"] = scores.astype(float)
            df_global_resultados["Umbral_Score"] = float(score_threshold)
            df_global_resultados["Contaminacion_Modelo"] = float(contaminacion_tipo)
            df_global_resultados["Valor"] = global_features["monto"].astype(float)

            transacciones_if.extend(df_global_resultados.to_dict("records"))

            resultados_if_por_tipo.append(
                {
                    "Tipo_Transaccion": tipo_pershing,
                    "N_Global": n_total,
                    "Contaminacion_Modelo": float(contaminacion_tipo),
                    "Umbral_Score": float(score_threshold),
                    "Normales": int(n_normal),
                    "Anomalias_Total": int(n_muy_alta),
                    "Pct_Anomalias": float((n_muy_alta / n_total * 100) if n_total else 0.0),
                }
            )

        df_resultados_if = pd.DataFrame(resultados_if_por_tipo)
        df_transacciones_if = pd.DataFrame(transacciones_if)

        if "Probabilidad_Normal" not in df_transacciones_if.columns:
            df_transacciones_if["Probabilidad_Normal"] = pd.Series(
                index=df_transacciones_if.index, dtype=float
            )

        transacciones_rf = globals().get("transacciones_rf")
        if isinstance(transacciones_rf, list):
            for fila in transacciones_rf:
                prob = float(fila.get("Probabilidad_Normal", np.nan))
                if np.isnan(prob):
                    continue
                cont = obtener_contaminacion_tipo(fila.get("Tipo_Transaccion"))
                umbral_prob = 1 - cont
                fila["Clasificacion"] = CLASIF_ATIPICO if prob < umbral_prob else CLASIF_NORMAL

        print(f"\n{'═' * 100}")
        if not df_resultados_if.empty:
            print("\n📊 RESULTADOS POR TIPO:")
            print(df_resultados_if.to_string(index=False))
        else:
            print("⚠️ No se generaron resultados.")

        ruta_excel = os.path.join(self.obtener_ruta(), "excel", "isolation_forest_anomalias.xlsx")
        os.makedirs(os.path.dirname(ruta_excel), exist_ok=True)

        df_alertas = pd.DataFrame()
        with pd.ExcelWriter(ruta_excel, engine="openpyxl") as writer:
            df_resultados_if.to_excel(writer, sheet_name="Resumen", index=False)
            if df_transacciones_if.empty:
                df_transacciones_if["Clasificacion"] = pd.Series(index=df_transacciones_if.index, dtype=str)
            else:
                df_transacciones_if["Clasificacion"] = df_transacciones_if["Clasificacion"].fillna(CLASIF_NORMAL)
            df_transacciones_if.to_excel(writer, sheet_name="Todas_Transacciones", index=False)

            df_alertas = df_transacciones_if[
                df_transacciones_if["Clasificacion"] == CLASIF_ATIPICO
            ].sort_values("Probabilidad_Normal")
            df_alertas.to_excel(writer, sheet_name="Anomalias_Altas", index=False)
        print(f"   🚨 Atípicos: {len(df_alertas)}")

        self.resultados_isolation_forest = df_resultados_if
        self.transacciones_isolation_forest = df_transacciones_if

        tabla_lz = "    "
        self.sp.subir_df(self.transacciones_isolation_forest, tabla_lz, modo="overwrite")

        try:
            import matplotlib.pyplot as plt
        except ImportError as exc:
            print(f"⚠️ Visualización no generada (dependencia faltante: {exc}).")
        else:
            viz_dir = os.path.join(self.obtener_ruta(), "visualizaciones_isolation_forest")
            os.makedirs(viz_dir, exist_ok=True)
            pdf_path = os.path.join(viz_dir, "isolation_forest_nodos.pdf")
            with PdfPages(pdf_path) as pdf:
                for tipo, modelo in modelos_if.items():
                    subset = pershing_features[pershing_features["tipo_transaccion"] == tipo]
                    if subset.empty:
                        continue
                    X = subset[feature_cols].fillna(0).values
                    X_scaled = scalers[tipo].transform(X)
                    scores = modelo.decision_function(X_scaled)
                    pca = PCA(n_components=2, random_state=42)
                    coords = pca.fit_transform(X_scaled)

                    fig, axes = plt.subplots(1, 2, figsize=(14, 6))
                    norm = Normalize(vmin=float(scores.min()), vmax=float(scores.max()))
                    scatter = axes[0].scatter(
                    coords[:, 0],
                    coords[:, 1],
                    c=scores,
                    cmap="coolwarm",
                    norm=norm,
                    edgecolor="k",
                    alpha=0.85,
                    )
                    axes[0].set_title(f"{tipo} · Proyección PCA")
                    axes[0].set_xlabel("Componente 1")
                    axes[0].set_ylabel("Componente 2")
                    fig.colorbar(scatter, ax=axes[0], label="Score Isolation Forest", shrink=0.8)
                    axes[0].axhline(0, color="gray", linestyle="--", linewidth=0.6)
                    axes[0].axvline(0, color="gray", linestyle="--", linewidth=0.6)

                    arbol = modelo.estimators_[0]
                    plot_tree(
                    arbol,
                    feature_names=feature_cols,
                    max_depth=4,
                    filled=True,
                    impurity=False,
                    fontsize=6,
                    ax=axes[1],
                    )
                    axes[1].set_title(f"{tipo} · Árbol base (profundidad ≤ 4)")

                    fig.tight_layout()
                    png_path = os.path.join(
                    viz_dir,
                    f"{tipo.lower().replace(' ', '_').replace('/', '_')}_visual.png",
                    )
                    pdf.savefig(fig, bbox_inches="tight")
                    fig.savefig(png_path, dpi=200, bbox_inches="tight")
                    plt.close(fig)
                    print(f"   ✓ Visualización de nodos y convergencia guardada en {png_path}")
                print(f"📁 Compilado visual disponible en {pdf_path}")
