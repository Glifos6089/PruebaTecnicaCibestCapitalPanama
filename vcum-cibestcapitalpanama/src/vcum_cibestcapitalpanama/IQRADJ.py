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
from orquestador2.step 	    import Step
from datetime	       	 import datetime
from dateutil.relativedelta import relativedelta
import json
import pkg_resources
import os
import pandas as pd
import numpy as np
from statsmodels.stats.stattools import medcouple
import matplotlib.pyplot as plt


class IQRAdjust(Step):
    """
    Aplica un IQR ajustado por cliente y tipo de transacción para identificar
    montos fuera de perfil en la ventana reciente.
    """

    @staticmethod
    def obtener_ruta():
        return pkg_resources.resource_filename(__name__, "static")

    def ejecutar(self):
        self.evaluar_iqr()

    def evaluar_iqr(self):
        ih = self.getHelper()
        self.sp = self.getSparky()
        # -------------------------
        # 1. Insumos desde Impala
        # -------------------------
        query_pershing = """
        SELECT
            CAST(COALESCE(cuenta_oyd, 0) AS BIGINT)       AS codigo_oyd,
            UPPER(TRIM(tipo_transaccion))                 AS tipo_transaccion,
            CAST(activity_amount AS DOUBLE)               AS monto_hist
        FROM proceso_cumplimiento.rgarzon_prueba_pershing
        WHERE activity_amount IS NOT NULL
          AND tipo_transaccion IS NOT NULL
        """
        query_global = """
        SELECT
            _c0                                     AS id_registro,
            UPPER(TRIM(detalle))                 AS tipo_transaccion,
            CAST(COALESCE(valorcr,0) - COALESCE(valordb,0) AS DOUBLE) AS monto_actual,
            fecha,
            banco,
            archivoorigen AS archivo_origen
        FROM proceso_cumplimiento.rgarzon_prueba_global
        WHERE detalle IS NOT NULL
        """

        df_hist = ih.obtener_dataframe(query_pershing)
        df_actual = ih.obtener_dataframe(query_global)

        tipos_objetivo = (
            df_hist['tipo_transaccion']
            .value_counts()
            .head(4)
            .index
            .tolist()
        )

        def _umbral_ajustado(serie: pd.Series) -> pd.Series:
            datos = np.asarray(serie.dropna(), dtype=float)
            if datos.size == 0:
                return pd.Series(
                    {
                    'umbral_inferior': np.nan,
                    'umbral_superior': np.nan,
                    'medcouple': np.nan,
                    }
                )
            q1 = np.percentile(datos, 25)
            q3 = np.percentile(datos, 75)
            iqr = q3 - q1
            mc = 0.0
            if datos.size >= 3:
                mc = float(medcouple(datos))
            if np.isnan(mc):
                mc = 0.0
            if iqr == 0:
                inferior = q1
                superior = q3
            elif mc > 0:
                inferior = q1 - 1.5 * np.exp(-4 * mc) * iqr
                superior = q3 + 1.5 * np.exp(3 * mc) * iqr
            elif mc < 0:
                inferior = q1 - 1.5 * np.exp(-3 * mc) * iqr
                superior = q3 + 1.5 * np.exp(4 * mc) * iqr
            else:
                inferior = q1 - 1.5 * iqr
                superior = q3 + 1.5 * iqr
            return pd.Series(
            {
                'umbral_inferior': inferior,
                'umbral_superior': superior,
                'medcouple': mc,
                'iqr': iqr,
                'q1': q1,
                'q3': q3,
            }
            )

        df_hist_filtrado = df_hist[df_hist['tipo_transaccion'].isin(tipos_objetivo)].copy()
        umbrales = (
            df_hist_filtrado.groupby('tipo_transaccion')['monto_hist']
            .apply(_umbral_ajustado)
            .unstack()
            .reset_index()
        )
        print(umbrales)
        print(tipos_objetivo)
        print(df_actual['tipo_transaccion'].unique())
        df_actual_filtrado = df_actual[df_actual['tipo_transaccion'].isin(tipos_objetivo)].copy()
        print(df_actual_filtrado.head())
        df_actual_filtrado = df_actual_filtrado.merge(
            umbrales[['tipo_transaccion', 'umbral_inferior', 'umbral_superior']],
            on='tipo_transaccion',
            how='left',
        )
        df_actual_filtrado['es_atipico'] = (
            (df_actual_filtrado['monto_actual'] < df_actual_filtrado['umbral_inferior'])
            | (df_actual_filtrado['monto_actual'] > df_actual_filtrado['umbral_superior'])
        )
        print(df_actual_filtrado.head(10))
        self.umbrales_ajustados = umbrales
        self.actual_evaluado = df_actual_filtrado
        self.actual_evaluado.to_csv(
            os.path.join(
                self.obtener_ruta(),
                "excel\\evaluacion_iqr_ajustado.csv"
            ), index=False
        )

        tabla_lz = "proceso_cumplimiento.lz_evaluacion_iqr_ajustado"
        self.sp.subir_df(self.actual_evaluado, tabla_lz, modo="overwrite")
        