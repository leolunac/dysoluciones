from django.urls import path
from . import bienes_views as views
app_name="bienes"
urlpatterns=[
    path("",views.lista_bienes,name="lista"),
    path("nuevo/",views.formulario_bien,name="nuevo"),
    path("entregar/",views.custodia_bienes,{"tipo":"ENTREGA"},name="entregar"),
    path("devolver/",views.custodia_bienes,{"tipo":"DEVOLUCION"},name="devolver"),
    path("reporte/",views.reporte_bienes,name="reporte"),
    path("reporte.xlsx",views.excel_bienes,name="excel"),
    path("actas/<int:acta_id>/",views.acta_bienes,name="acta_bienes"),
    path("<int:bien_id>/",views.detalle_bien,name="detalle_bien"),
    path("<int:bien_id>/editar/",views.formulario_bien,name="editar"),
    path("<int:bien_id>/estado/",views.estado_bien,name="estado"),
    path("<int:bien_id>/factura/",views.factura_bien,name="factura"),
]
