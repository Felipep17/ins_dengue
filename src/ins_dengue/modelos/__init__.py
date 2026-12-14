"""Pronóstico de la tasa de incidencia de dengue por Bayes empírico (h = 1…4 semanas, departamento y municipio).

Réplica del marco del 9 de diciembre (12 enfoques, misma validación espacio-temporal para todos) con la tasa EB como
objetivo. Módulos:

* ``panel``        tablas de modelación por nivel y horizonte, vecindad, zonas LLTO y particiones.
* ``metricas``     MAPE e intervalos conformales.
* ``estadisticos`` GLMM (CAR de Leroux + RW2 cíclico), bayesiano tipo INLA, GTWR y TSIR + intensidad espacial.
* ``ml``           LightGBM, XGBoost, Random Forest, MLP y LSTM.
* ``correr``       Optuna, origen expansivo, LLTO, pronóstico 2026 y partes versionadas.
* ``reporte``      tablas, figuras, explicabilidad y diagnósticos.
"""
