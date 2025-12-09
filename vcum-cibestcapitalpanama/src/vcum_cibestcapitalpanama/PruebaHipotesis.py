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
from datetime	       		import datetime
from dateutil.relativedelta import relativedelta
import json
import pkg_resources
import os
import pandas as pd
from pathlib import Path
from scipy.stats import ttest_ind
from statsmodels.stats.proportion import proportions_ztest


class PruebaHipotesis(Step):
    """
    Clase encargada de la ejecución de las pruebas de hipotesis correspondiente al ejercicio
    de cibest capital panama.
    """

    @staticmethod
    def obtener_ruta():
        """
        Función encargada de identificar la
        carpeta static relacionada al paquete
        ------
        Return
        ------
        ruta_src : string
        Ruta static en el sistema o entorno de
        los recursos del paquete
        """
        return pkg_resources.resource_filename(__name__, 'static')

    def obtener_params(self):
        """
        Función encargada de obtener los parámetros
        necesarios para la ejecución del paso.
        ------
        Return
        ------
        params : dictionary
        Parámetros necesarios para ejecutar el paso.
        """
        #PARAMETROS GENERALES DEL PASO
        params = self.getGlobalConfiguration()["parametros_lz"]
        now = datetime.today()
        params_default = {
            "kwargs_year"  : now.year,
            "kwargs_month" : now.month,
            "kwargs_day"   : now.day
        }
        params_default.update(self.kwa)
        now = datetime(
            params_default["kwargs_year"]
            , params_default["kwargs_month"]
            , params_default["kwargs_day"]
        )
        params_calc = {
            #FECHAS
            "f_corte_y"  : \
                str((now + relativedelta(months=-1)).year),
            "f_corte_m"  : \
                str((now + relativedelta(months=-1)).month),
            "f_corte_d"  : \
                str((now + relativedelta(months=-1)).day),
            "f_actual_y" : \
                str(now.year),
            "f_actual_m" : \
                str(now.month),
            "f_actual_d" : \
                str(now.day)
        }
        params.update(params_calc)
        params.update(self.kwa)
        params.pop("password", None)
        return params

    def ejecutar(self):
        """
        Función que ejecuta el paso de la clase.
        """
        # self.log.info(json.dumps(
        #     self.obtener_params(), \
        #     indent = 4, sort_keys = True))
        # self.executeTasks()
        self.PruebaHipotesis()

    def ejecutar_modulos(self):
        """
        Función que ejecuta los módulos de información.
        """
        self.executeFolder(self.getSQLPath() + \
            type(self).__name__, self.obtener_params())
        
    def PruebaHipotesis(self):
        """
        Pruebas de hipótesis (media de montos) para identificar diferencias significativas
        entre la ventana reciente (Movimientos_Cuenta_Global) y el histórico (Movimientos_Pershing)
        para los cuatro tipos de transacción requeridos.
        """
        self.params = self.obtener_params()
        self.hp = self.getHelper()
        self.sp = self.getSparky()

        # Mapas de tipos

        tipos_global = {
            "ACH RECIBIDOS": "ENTRADA",
            "TRANSFERENCIA RECIBIDA": "ENTRADA",
            "ACH ENVIADOS": "SALIDA",
            "TRANSFERENCIA ENVIADA": "SALIDA"
        }

        # ---------------------------------------------------------------------------
        # 1. Obtener data desde Impala con el helper del Orquestador
        # ---------------------------------------------------------------------------
        ih = self.getHelper()  # si estás fuera del Step, crea/inyecta el helper correspondiente

        query_global = """
        SELECT
            UPPER(TRIM(detalle))            AS detalle,
            CAST(COALESCE(valorcr, 0) AS DOUBLE)         AS valorcr,
            CAST(COALESCE(valordb, 0) AS DOUBLE)         AS valordb,
            ABS(CAST(COALESCE(valorcr, 0) - COALESCE(valordb, 0) AS DOUBLE)) AS monto_neto
        FROM proceso_cumplimiento.rgarzon_prueba_global
        """

        query_pershing = """
        SELECT
            UPPER(TRIM(transaction_description)) AS transaction_description,
            CAST(COALESCE(activity_amount, 0) AS DOUBLE)      AS activity_amount
        FROM proceso_cumplimiento.rgarzon_prueba_pershing
        """

        df_global = ih.obtener_dataframe(query_global)
        df_pershing = ih.obtener_dataframe(query_pershing)

        # 3. Normalización y etiquetado
        # Los datos ya vienen mapeados desde las tablas, solo asignar categorías directamente
        df_global["categoria"] = df_global["detalle"].apply(
            lambda x: "ENTRADA" if "RECIB" in x else "SALIDA"
        )
        df_pershing["categoria"] = df_pershing["transaction_description"].apply(
            lambda x: "ENTRADA" if "RECEIVED" in x or "RFF" in x else "SALIDA"
        )

        # Filtrar registros que sí pertenecen a las categorías definidas
        df_global = df_global[df_global["categoria"].notna()]
        df_pershing = df_pershing[df_pershing["categoria"].notna()]
    
        resultados = []

        for tipo_global, categoria in tipos_global.items():
            # muestra actual: solo el tipo específico de Cuenta Global
            print(df_global[df_global["detalle"] == tipo_global])
            muestra_actual = df_global[df_global["detalle"] == tipo_global]["monto_neto"].dropna()

            # muestra histórica: todas las transacciones de Pershing con la misma categoría (entrada/salida)
            muestra_hist = df_pershing[df_pershing["categoria"] == categoria]["activity_amount"].dropna()

            print(muestra_actual)

            if len(muestra_hist) < 2 or len(muestra_actual) < 2:
                resultados.append({
                    "tipo_global": tipo_global,
                    "categoria": categoria,
                    "n_hist": len(muestra_hist),
                    "n_actual": len(muestra_actual),
                    "media_hist": muestra_hist.mean() if len(muestra_hist) else None,
                    "media_actual": muestra_actual.mean() if len(muestra_actual) else None,
                    "p_value": None,
                    "comentario": "No hay suficientes datos para ejecutar la prueba",
                })
                continue

            estadistico, p_value = ttest_ind(
                muestra_actual,
                muestra_hist,
                equal_var=False,
                alternative="two-sided"
            )

            resultados.append({
                "tipo_global": tipo_global,
                "categoria": categoria,
                "n_hist": len(muestra_hist),
                "n_actual": len(muestra_actual),
                "media_hist": muestra_hist.mean(),
                "media_actual": muestra_actual.mean(),
                "p_value": p_value,
                "rechaza_H0": p_value < 0.05,
                "comentario": "Se detecta diferencia significativa" if p_value < 0.05
                            else "No se detecta diferencia significativa",
            })

        df_resultados = pd.DataFrame(resultados)
        print(df_resultados.to_string(index=False))
        df_resultados.to_csv(
            os.path.join(
                self.obtener_ruta(),
                "excel\\pruebas_hipotesis_tipos.csv"
            ), index=False)
        self.log.info("Pruebas de hipótesis completadas y resultados guardados.")
        