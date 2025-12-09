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
import pkg_resources
import pandas as pd


class InsumoFinal(Step):
    """
    Se crea el insumo final con las transacciones para poder tomar decisiones
    """

    @staticmethod
    def obtener_ruta():
        return pkg_resources.resource_filename(__name__, "static")

    def ejecutar(self):
        self.CrearInsumoFinal()

    def CrearInsumoFinal(self):

        ih = self.getHelper()
        self.sp = self.getSparky()

        query_iqr = """
        SELECT *
        FROM proceso_cumplimiento.lz_evaluacion_iqr_ajustado
        """
        query_insolation = """
        SELECT *
        FROM proceso_cumplimiento.lz_evaluacion_isolation_forest
        """

        df_hist = ih.obtener_dataframe(query_iqr)
        df_actual = ih.obtener_dataframe(query_insolation)


        id_col = "id_registro"

        if "es_atipico" not in df_hist.columns:
            df_hist["es_atipico"] = pd.NA

        flag_if_col = "clasificacion" if "clasificacion" in df_actual.columns else "score_if"
        if flag_if_col not in df_actual.columns:
            df_actual[flag_if_col] = pd.NA

        df_hist_flags = df_hist[[id_col, "es_atipico"]].rename(columns={"es_atipico": "es_atipico_iqr"})
        df_actual_flags = df_actual[[id_col, flag_if_col]].rename(columns={flag_if_col: "es_atipico_if"})

        flags = pd.merge(df_actual_flags, df_hist_flags, on=id_col, how="outer")

        required_hist_columns = [
            id_col,
            "codigo_oyd",
            "tipo_transaccion",
            "monto_actual",
            "es_fuera_perfil_iqr",
            "fecha",
        ]
        required_actual_columns = [
            id_col,
            "codigo_oyd",
            "tipo_transaccion",
            "monto_actual",
            "fecha",
        ]

        for column in required_hist_columns:
            if column not in df_hist.columns:
                if column == "es_fuera_perfil_iqr":
                    df_hist[column] = False
                elif column == "fecha":
                    df_hist[column] = pd.NaT
                else:
                    df_hist[column] = pd.NA

        for column in required_actual_columns:
            if column not in df_actual.columns:
                if column == "fecha":
                    df_actual[column] = pd.NaT
                else:
                    df_actual[column] = pd.NA

        df_hist_info = df_hist[required_hist_columns]
        df_actual_info = df_actual[required_actual_columns]

        combined_info = df_actual_info.merge(
            df_hist_info,
            on=id_col,
            how="outer",
            validate="one_to_one"
        )

        self.transacciones_isolation_forest = combined_info.merge(
            flags,
            on=id_col,
            how="left"
        )
        
        tabla_lz = "proceso_cumplimiento.lz_insumo_final_cibestcapitalpanama"
        self.sp.subir_df(self.transacciones_isolation_forest, tabla_lz, modo="overwrite")
