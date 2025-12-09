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


class ExtractTransformLoad(Step):
    """
    Clase encargada de la ejecución de los ETLs
    necesarios para extraer y procesar la información
    de interés de la rutina.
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
        self.Subir_Datos()

    def ejecutar_modulos(self):
        """
        Función que ejecuta los módulos de información.
        """
        self.executeFolder(self.getSQLPath() + \
            type(self).__name__, self.obtener_params())
        
    def Subir_Datos(self):
        """
        Función que carga los excel a la lz
        """
        self.params = self.obtener_params()
        self.hp = self.getHelper()
        self.sp = self.getSparky()

        movimientos_cuenta_global = pd.read_excel(
            os.path.join(
                self.obtener_ruta(),
                'excel\MOVIMIENTOS_CUENTA_GLOBAL.xlsx'
            )
        )

        movimientos_pershing = pd.read_excel(
            os.path.join(
                self.obtener_ruta(),
                'excel\MOVIMIENTOS_PERSHING.xlsx'
            )
        )

        # Normalizar nombres de columnas
        movimientos_cuenta_global.columns = movimientos_cuenta_global.columns.str.strip().str.lower().str.replace(' ', '_').str.replace('[^a-z0-9_]', '', regex=True)
        movimientos_pershing.columns = movimientos_pershing.columns.str.strip().str.lower().str.replace(' ', '_').str.replace('[^a-z0-9_]', '', regex=True)

        # Inferir y castear tipos de datos para movimientos_cuenta_global
        for col in movimientos_cuenta_global.columns:
            if movimientos_cuenta_global[col].dtype == 'object':
                # Intentar convertir a numérico
                numeric_series = pd.to_numeric(movimientos_cuenta_global[col], errors='coerce')
                if numeric_series.notna().sum() / len(movimientos_cuenta_global) > 0.5:
                    # Si más del 50% son numéricos, convertir
                    if (numeric_series % 1 == 0).all():
                        movimientos_cuenta_global[col] = numeric_series.astype('Int64')
                    else:
                        movimientos_cuenta_global[col] = numeric_series.astype('float64')
                else:
                    movimientos_cuenta_global[col] = movimientos_cuenta_global[col].astype('string')
            elif movimientos_cuenta_global[col].dtype in ['int64', 'float64']:
                if movimientos_cuenta_global[col].dtype == 'int64':
                    movimientos_cuenta_global[col] = movimientos_cuenta_global[col].astype('Int64')
                else:
                    movimientos_cuenta_global[col] = movimientos_cuenta_global[col].astype('float64')

        # Inferir y castear tipos de datos para movimientos_pershing
        for col in movimientos_pershing.columns:
            if movimientos_pershing[col].dtype == 'object':
                numeric_series = pd.to_numeric(movimientos_pershing[col], errors='coerce')
                if numeric_series.notna().sum() / len(movimientos_pershing) > 0.5:
                    if (numeric_series % 1 == 0).all():
                        movimientos_pershing[col] = numeric_series.astype('Int64')
                    else:
                        movimientos_pershing[col] = numeric_series.astype('float64')
                else:
                    movimientos_pershing[col] = movimientos_pershing[col].astype('string')
            elif movimientos_pershing[col].dtype in ['int64', 'float64']:
                if movimientos_pershing[col].dtype == 'int64':
                    movimientos_pershing[col] = movimientos_pershing[col].astype('Int64')
                else:
                    movimientos_pershing[col] = movimientos_pershing[col].astype('float64')

        security_bancolombia = movimientos_pershing[movimientos_pershing['security_name'].str.contains('BANCOLOMBIA', case=False, na=False) & 
                                 movimientos_pershing['security_name'].str.contains('PANAMA', case=False, na=False)]['security_name'].unique()

        # Crear la nueva columna tipo_transaccion basada en si security_name está en security_bancolombia
        movimientos_pershing['tipo_transaccion'] = movimientos_pershing['security_name'].apply(
            lambda x: 'TRANSFERENCIA' if x in security_bancolombia else 'ACH'
        )

        def _ajustar_tipo(row):
            base = row["tipo_transaccion"]
            desc = row.get("transaction_description", "") or ""
            if "RFF" in desc:
                return f"{base} RECIBIDOS" if base == "ACH" else f"{base} RECIBIDA"
            if "SFF" in desc:
                return f"{base} ENVIADOS" if base == "ACH" else f"{base} ENVIADA"
            return base

        movimientos_pershing["tipo_transaccion"] = movimientos_pershing.apply(_ajustar_tipo, axis=1)

        print(movimientos_cuenta_global.head())
        print(movimientos_pershing.head())
        self.sp.subir_df(movimientos_cuenta_global, 'proceso_cumplimiento.rgarzon_prueba_global',modo="overwrite")
        self.sp.subir_df(movimientos_pershing, 'proceso_cumplimiento.rgarzon_prueba_pershing',modo="overwrite")