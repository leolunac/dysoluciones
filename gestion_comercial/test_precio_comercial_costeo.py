"""El precio comercial clasificado no se sustituye por referencias de bodega."""
from decimal import Decimal
from django.test import TestCase
from django.core.exceptions import ValidationError, PermissionDenied
from datetime import date, time
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from operacion.models import Cliente, Tecnico, Emergencia, ActividadTecnico
from .modelos_costeo import ConfiguracionCosteo
from .calculos_costeo import reglas_iniciales
from .costeo_servicios import crear_costeo, actualizar_origen
from .models import RevisionMaterialUtilizado, CatalogoPrecio
from operacion.models import Accesorio, AccesorioActividad
from inventario.models import ProductoInventario


class PrecioComercialCosteoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.fact=U.objects.create_user('fact_costeo');cls.coord=U.objects.create_user('coord_costeo');cls.ger=U.objects.create_user('ger_costeo');cls.otra=U.objects.create_user('otra_fact_costeo');cls.sin=U.objects.create_user('sin_permiso_costeo')
        for u,g in [(cls.fact,'GESTION_FACTURACION'),(cls.coord,'GESTION_COORDINADOR'),(cls.ger,'GESTION_GERENCIA'),(cls.otra,'GESTION_FACTURACION')]:u.groups.add(Group.objects.get_or_create(name=g)[0])
        cls.cliente=Cliente.objects.create(nombre='Unidad costeo',tipo_contrato='SIN_CONTRATO')
        cls.otrocliente=Cliente.objects.create(nombre='Otra unidad costeo',tipo_contrato='SIN_CONTRATO')
        cls.tecnico=Tecnico.objects.create(nombre='Técnico costeo',telefono='1',especialidad='Bombas',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.servicio=Emergencia.objects.create(cliente=cls.cliente,tecnico=cls.tecnico,numero_caso='EM-COSTEO')
        cls.informe=ActividadTecnico.objects.create(cliente=cls.cliente,tecnico=cls.tecnico,servicio=cls.servicio,
            fecha=date(2026,12,14),hora_llegada=time(17),hora_salida=time(18,30),diagnostico='Daño tubería',labor_realizada='Cambio de unión',numero_informe='COR-COSTEO',enviado_en=timezone.now())
        cls.conf=ConfiguracionCosteo.objects.create(nombre='2026',vigente_desde=date(2026,1,1),reglas=reglas_iniciales(),creado_por=cls.ger)
        cls.accesorio=Accesorio.objects.create(codigo='COST01',descripcion='Unión costeo')
        cls.producto=ProductoInventario.objects.create(accesorio=cls.accesorio,costo_neto_ultimo=10000)
        cls.catalogo=CatalogoPrecio.objects.create(codigo='COST01',descripcion='Unión costeo',valor=18000)
        cls.consumo=AccesorioActividad.objects.create(actividad=cls.informe,accesorio=cls.accesorio,cantidad=2)
        cls.revision=RevisionMaterialUtilizado.objects.create(consumo=cls.consumo,estado='FACTURAR',descripcion_snapshot='Unión costeo',codigo_snapshot='COST01',cantidad_snapshot=2,catalogo_precio=cls.catalogo,valor_unitario_sugerido=18000)

    def preparar(self):
        self.producto.precio_referencia = Decimal('10000')
        self.producto.save()
        self.revision.valor_unitario_sugerido = Decimal('10500')
        self.revision.save()
        return crear_costeo(self.informe.pk, self.fact, self.conf.pk)[0]

    def test_nueva_liquidacion_costo_10000_y_venta_10500(self):
        c = self.preparar()
        l = c.lineas.get(origen__tipo='material')
        self.assertEqual(l.costo_unitario, Decimal('10000'))
        self.assertEqual(l.base_cobro_unitario, Decimal('10500'))
        self.assertEqual(l.detalle.valor_unitario, Decimal('10500'))
        self.assertEqual(l.subtotal_base_cobro, Decimal('21000'))
        self.assertEqual(l.origen['base_sugerida'], '10500.00')

    def test_precio_snapshot_no_cambia_con_catalogo_posterior(self):
        self.catalogo.valor = Decimal('99999')
        self.catalogo.save()
        c = self.preparar()
        self.assertEqual(c.lineas.get(origen__tipo='material').base_cobro_unitario, Decimal('10500'))

    def test_reabrir_conserva_ajuste_guardado(self):
        c = self.preparar()
        l = c.lineas.get(origen__tipo='material')
        l.base_cobro_unitario = Decimal('11000')
        l.save()
        existente, creado = crear_costeo(self.informe.pk, self.fact, self.conf.pk)
        self.assertFalse(creado)
        self.assertEqual(existente.lineas.get(pk=l.pk).base_cobro_unitario, Decimal('11000'))

    def test_actualizar_incorpora_venta_catalogada_y_preserva_linea_existente(self):
        c = self.preparar()
        a = Accesorio.objects.create(codigo='NUEVO', descripcion='Otro buje')
        ProductoInventario.objects.create(accesorio=a, costo_neto_ultimo=10000, precio_referencia=10000)
        cat = CatalogoPrecio.objects.create(codigo='NUEVO', descripcion='Otro buje', valor=10500)
        consumo = AccesorioActividad.objects.create(actividad=self.informe, accesorio=a, cantidad=1)
        RevisionMaterialUtilizado.objects.create(consumo=consumo, estado='FACTURAR',
            descripcion_snapshot='Otro buje', codigo_snapshot='NUEVO', cantidad_snapshot=1,
            catalogo_precio=cat, valor_unitario_sugerido=10500)
        original = c.lineas.get(origen__tipo='material')
        original.base_cobro_unitario = Decimal('11000')
        original.save()
        actualizar_origen(c.liquidacion_id, self.fact, c.version)
        self.assertEqual(c.lineas.get(clave=f'material:{consumo.pk}').base_cobro_unitario, Decimal('10500'))
        original.refresh_from_db()
        self.assertEqual(original.base_cobro_unitario, Decimal('11000'))

    def test_sin_precio_comercial_no_sustituye_por_inventario(self):
        self.revision.valor_unitario_sugerido = None
        self.revision.save()
        with self.assertRaisesMessage(ValidationError, 'precio comercial válido'):
            crear_costeo(self.informe.pk, self.fact, self.conf.pk)

    def test_actualizar_aprobada_no_modifica_precios(self):
        c = self.preparar()
        liq = c.liquidacion
        liq.estado = 'LISTA_FACTURAR'
        liq.save()
        with self.assertRaises((PermissionDenied, ValidationError)):
            actualizar_origen(liq.pk, self.fact, c.version)
