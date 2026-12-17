from .views_lavados_facturacion import lavados_para_liquidar, liquidar_lavado
from . import views_costeo
from . import views_conceptos
from django.urls import path

from . import views
from . import facturacion_pases
from . import materiales_facturacion


app_name = "gestion_comercial"


urlpatterns = [
    path('lavados/',lavados_para_liquidar,name='lavados_para_liquidar'),
    path('lavados/<int:informe_id>/liquidar/',liquidar_lavado,name='liquidar_lavado'),
    path('liquidaciones-compartidas/', views_costeo.listado_liquidaciones, name='listado_liquidaciones'),
    path('servicios-para-liquidar/', views_costeo.servicios_liquidar, name='servicios_liquidar'),
    path('costeo/configuracion/', views_costeo.configuracion_costeo, name='configuracion_costeo'),
    path('costeo/preparar/<int:informe_id>/', views_costeo.preparar_costeo, name='preparar_costeo'),
    path('<int:liquidacion_id>/costeo/', views_costeo.detalle_costeo, name='detalle_costeo'),
    path('<int:liquidacion_id>/costeo/estado/', views_costeo.estado_costeo, name='estado_costeo'),
    path("<int:liquidacion_id>/concepto-coordinador/", views_conceptos.guardar_concepto_coordinador, name="guardar_concepto_coordinador"),

    # =====================================================
    # PANEL GESTIÓN COMERCIAL
    # =====================================================

    path(
        "",
        views.panel_gestion_comercial,
        name="panel",
    ),

    path(
        "materiales-utilizados/",
        materiales_facturacion.lista_materiales_utilizados,
        name="lista_materiales_utilizados",
    ),

    path(
        "materiales-utilizados/<int:consumo_id>/clasificar/",
        materiales_facturacion.clasificar_material_utilizado,
        name="clasificar_material_utilizado",
    ),

    path(
        "<int:liquidacion_id>/agregar-materiales-utilizados/",
        materiales_facturacion.agregar_materiales_liquidacion,
        name="agregar_materiales_liquidacion",
    ),


    # =====================================================
    # FACTURACION RECURRENTE DE CONTRATOS / PASES
    # =====================================================

    path(
        "facturacion-pases/",
        facturacion_pases.consolidado_facturacion_pases,
        name="consolidado_facturacion_pases",
    ),

    path(
        "facturacion-pases/mes/<str:mes>/",
        facturacion_pases.consolidado_facturacion_pases,
        name="consolidado_facturacion_pases_mes",
    ),

    path(
        "facturacion-pases/<int:facturacion_id>/registrar/",
        facturacion_pases.registrar_factura_pase,
        name="registrar_factura_pase",
    ),

    # =====================================================
    # CONTRATOS / PASES
    # =====================================================

    path(
        "contratos/",
        views.lista_contratos_pases,
        name="lista_contratos_pases",
    ),

    path(
        "contratos/nuevo/",
        views.nuevo_contrato_pase,
        name="nuevo_contrato_pase",
    ),

    path(
        "contratos/<int:contrato_id>/editar/",
        views.editar_contrato_pase,
        name="editar_contrato_pase",
    ),

    path(
        "contratos/<int:contrato_id>/editar/<str:guardado>/",
        views.editar_contrato_pase,
        name="editar_contrato_pase_guardado",
    ),

    # =====================================================
    # LIQUIDACIONES
    # =====================================================

    path(
        "nueva/",
        views.nueva_liquidacion,
        name="nueva_liquidacion",
    ),

    path(
        "<int:liquidacion_id>/editar/",
        views.editar_liquidacion,
        name="editar_liquidacion",
    ),

    path(
        "<int:liquidacion_id>/crear-accesorio/",
        views.crear_accesorio,
        name="crear_accesorio",
    ),

    path(
        "<int:liquidacion_id>/enviar-revision/",
        views.enviar_revision,
        name="enviar_revision",
    ),

    path(
        "detalle/<int:detalle_id>/eliminar/",
        views.eliminar_detalle,
        name="eliminar_detalle",
    ),

    path(
        "detalle/<int:detalle_id>/editar/",
        views.editar_detalle,
        name="editar_detalle",
    ),

    path(
        "<int:liquidacion_id>/aprobar/",
        views.aprobar_liquidacion,
        name="aprobar_liquidacion",
    ),

    path(
        "<int:liquidacion_id>/devolver/",
        views.devolver_liquidacion,
        name="devolver_liquidacion",
    ),

    path(
        "<int:liquidacion_id>/enviar-facturacion/",
        views.enviar_facturacion,
        name="enviar_facturacion",
    ),

    path(
        "<int:liquidacion_id>/marcar-facturada/",
        views.marcar_facturada,
        name="marcar_facturada",
    ),

    # =====================================================
    # CONSOLIDADO DE FACTURACIÓN
    # =====================================================

    path(
        "consolidado-facturacion/",
        views.consolidado_facturacion,
        name="consolidado_facturacion",
    ),

    path(
        "consolidado-facturacion/exportar-excel/",
        views.exportar_facturacion_excel,
        name="exportar_facturacion_excel",
    ),

    # =====================================================
    # COTIZACIONES
    # =====================================================

    path(
        "cotizaciones/",
        views.lista_cotizaciones,
        name="lista_cotizaciones",
    ),

    path(
        "cotizaciones/nueva/",
        views.nueva_cotizacion,
        name="nueva_cotizacion",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/editar/",
        views.editar_cotizacion,
        name="editar_cotizacion",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/finalizar/",
        views.finalizar_elaboracion_cotizacion,
        name="finalizar_elaboracion_cotizacion",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/pdf/",
        views.generar_pdf_cotizacion,
        name="generar_pdf_cotizacion",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/marcar-enviada/",
        views.marcar_cotizacion_enviada,
        name="marcar_cotizacion_enviada",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/aprobar/",
        views.aprobar_cotizacion,
        name="aprobar_cotizacion",
    ),

    path(
        "cotizaciones/<int:cotizacion_id>/rechazar/",
        views.rechazar_cotizacion,
        name="rechazar_cotizacion",
    ),

    path(
        "cotizaciones/detalle/<int:detalle_id>/eliminar/",
        views.eliminar_detalle_cotizacion,
        name="eliminar_detalle_cotizacion",
    ),
]
