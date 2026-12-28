from django.urls import path

from . import views, desprendibles, views_horas, tablero_horas, consolidado_mensual, views_auxilio, views_liquidacion


app_name = "gestion_humana"

urlpatterns = [
    path("horas-tecnicos/liquidar/", views_liquidacion.mensual, name="liquidacion_mensual"),
    path("horas-tecnicos/liquidar/<int:pk>/", views_liquidacion.atencion, name="liquidar_atencion"),
    path("horas-tecnicos/parametros/", views_liquidacion.configurar, name="parametros_liquidacion"),

    path("horas-tecnicos/consolidado/", consolidado_mensual.consolidado, name="consolidado_mensual"),
    path("horas-tecnicos/consolidado/excel/", consolidado_mensual.excel_consolidado, name="excel_consolidado_mensual"),
    path("horas-tecnicos/auxilio/configurar/", views_auxilio.configurar, name="configurar_auxilio"),
    path("horas-tecnicos/detalle/<int:pk>/", tablero_horas.detalle, name="detalle_horas"),
    path("horas-tecnicos/tablero/", tablero_horas.tablero, name="tablero_horas"),
    path("horas-tecnicos/exportar/", tablero_horas.exportar, name="exportar_horas"),
    path("horas-tecnicos/pago/<int:pk>/", tablero_horas.gestionar, name="gestionar_pago_horas"),
    path("horas-tecnicos/", views_horas.listado, name="horas_tecnicos"),
    path("horas-tecnicos/<int:pk>/", views_horas.revisar, name="revisar_horas_tecnico"),
    path("desprendibles/", desprendibles.administrar, name="desprendibles_administrar"),
    path("desprendibles/<int:pk>/retirar/", desprendibles.retirar_desprendible, name="desprendibles_retirar"),
    path("mis-desprendibles/", desprendibles.mis_desprendibles, name="mis_desprendibles"),
    path("desprendibles/<int:pk>/descargar/", desprendibles.descargar, name="desprendibles_descargar"),
    path("", views.panel, name="panel"),
    path("empleados/nuevo/", views.crear_empleado, name="crear"),
    path("empleados/<int:empleado_id>/", views.detalle_empleado, name="detalle"),
    path("empleados/<int:empleado_id>/editar/", views.editar_empleado, name="editar"),
    path(
        "empleados/<int:empleado_id>/agregar/<str:tipo>/",
        views.agregar_registro,
        name="agregar_registro",
    ),
    path(
        "archivos/<str:tipo>/<int:registro_id>/",
        views.descargar_archivo,
        name="descargar_archivo",
    ),
]
