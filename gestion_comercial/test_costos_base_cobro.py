"""Regresiones de costo interno y base comercial; no modifican datos de produccion."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch, Mock
from django.test import SimpleTestCase
from .models import DetalleLiquidacion
from .modelos_costeo import LineaCosteo
from .forms_costeo import LineaCosteoForm
from .costeo_servicios import recalcular_costeo, valores_linea

D = Decimal


class CostosBaseCobroTests(SimpleTestCase):
    def linea(self, costo='8235', base='9150', cantidad='1', cobrable=True, tipo='MATERIAL'):
        return LineaCosteo(pk=1, cantidad=D(cantidad), costo_unitario=D(costo),
            base_cobro_unitario=None if base is None else D(base), costo_confirmado=True,
            cobrable=cobrable, origen={}, detalle=DetalleLiquidacion(tipo=tipo, descripcion='Prueba'))

    def calcular(self, lineas, modalidad='COSTOS'):
        c = SimpleNamespace(pk=1, lineas=Mock(), administracion=D('10'), utilidad=D('50'),
            iva=D('19'), modalidad=modalidad, cotizacion_snapshot={'base':'100000'})
        c.lineas.select_related.return_value = lineas
        liq = SimpleNamespace(pk=1)
        with patch('gestion_comercial.costeo_servicios.CosteoServicio.objects') as costes, \
             patch('gestion_comercial.costeo_servicios.Liquidacion.objects') as liquidaciones:
            costes.get.return_value = c
            recalcular_costeo(liq)
            costos_guardados = costes.filter.return_value.update.call_args.kwargs
            valores_guardados = liquidaciones.filter.return_value.update.call_args.kwargs
        return costos_guardados, valores_guardados

    def test_descuento_conserva_costo_y_base_distintos(self):
        c, v = self.calcular([self.linea(), self.linea('333','370'),
            self.linea('30000','30000',tipo='HORA_ADICIONAL')])
        self.assertEqual(c['costo_total'], D('38568'))
        self.assertEqual(c['costo_cobrable'], D('38568'))
        self.assertEqual(c['valor_administracion'], D('3952'))
        self.assertEqual(c['valor_utilidad'], D('19760'))
        self.assertEqual(v['subtotal_materiales'], D('9520'))
        self.assertEqual(v['valor_sin_iva'], D('63232'))
        self.assertEqual(v['valor_iva'], D('12014.08'))
        self.assertEqual(v['valor_total'], D('75246.08'))

    def test_historico_sin_base_explicita_conserva_calculo(self):
        linea = self.linea('100',None,cantidad='2')
        self.assertEqual(linea.base_unitaria_efectiva,D('100'))
        self.assertEqual(linea.subtotal_base_cobro,D('200'))
        c,v=self.calcular([linea])
        self.assertEqual(v['valor_total'],D('380.80'))
        self.assertIsNone(linea.base_cobro_unitario)

    def test_base_cero_no_se_sustituye_por_costo(self):
        c,v=self.calcular([self.linea('100','0')])
        self.assertEqual(c['costo_total'],D('100'))
        self.assertEqual(v['valor_total'],D('0'))

    def test_material_no_cobrable_solo_incrementa_costo_interno(self):
        c,v=self.calcular([self.linea('100','150',cobrable=False)])
        self.assertEqual(c['costo_total'],D('100'))
        self.assertEqual(c['costo_cobrable'],D('0'))
        self.assertEqual(v['valor_total'],D('0'))

    def test_cotizacion_global_no_suma_materiales_otra_vez(self):
        c,v=self.calcular([self.linea()],modalidad='COTIZACION')
        self.assertEqual(c['costo_total'],D('8235'))
        self.assertEqual(c['valor_administracion'],D('0'))
        self.assertEqual(v['valor_total'],D('119000'))

    def formulario(self, linea, **cambios):
        datos=dict(linea_id=linea.pk,cantidad=str(linea.cantidad),costo_unitario=str(linea.costo_unitario),
            base_cobro_unitario=str(linea.base_unitaria_efectiva),costo_confirmado='on',cobrable='on',observaciones='')
        datos.update(cambios)
        return LineaCosteoForm(datos,linea=linea)

    def test_subir_base_exige_motivo(self):
        f=self.formulario(self.linea(),base_cobro_unitario='10000')
        self.assertFalse(f.is_valid())
        self.assertIn('observaciones',f.errors)

    def test_bajar_base_con_motivo_es_valido(self):
        f=self.formulario(self.linea(),base_cobro_unitario='8000',observaciones='Descuento comercial autorizado')
        self.assertTrue(f.is_valid(),f.errors)
        self.assertEqual(f.cleaned_data['base_cobro_unitario'],D('8000'))

    def test_cambiar_costo_real_exige_motivo(self):
        f=self.formulario(self.linea(),costo_unitario='8200')
        self.assertFalse(f.is_valid())
        self.assertIn('observaciones',f.errors)

    def test_valores_negativos_no_se_aceptan(self):
        f=self.formulario(self.linea(),base_cobro_unitario='-1',observaciones='Prueba')
        self.assertFalse(f.is_valid())
        self.assertIn('base_cobro_unitario',f.errors)

    def test_sugerencias_no_se_alteran_desde_el_post(self):
        l=self.linea();l.origen={'costo_sugerido':'8235','base_sugerida':'9150'}
        f=self.formulario(l,costo_sugerido='1',base_sugerida='2')
        self.assertTrue(f.is_valid(),f.errors)
        self.assertEqual(f.cleaned_data['costo_sugerido'],D('8235'))
        self.assertEqual(f.cleaned_data['base_sugerida'],D('9150'))

    def test_material_no_permite_cambiar_consumo_o_clasificacion(self):
        l=self.linea();l.origen={'tipo':'material','consumo':123}
        with patch('operacion.models.AccesorioActividad.objects') as consumos:
            consumos.select_related.return_value.filter.return_value.first.return_value=None
            f=self.formulario(l,cantidad='99',cobrable='',observaciones='Prueba')
            self.assertTrue(f.is_valid(),f.errors)
        self.assertEqual(f.cleaned_data['cantidad'],D('1'))
        self.assertTrue(f.cleaned_data['cobrable'])

    def test_historial_incluye_costo_real_y_base(self):
        l=self.linea();l.observaciones='Descuento proveedor 10%'
        datos=valores_linea(l)
        self.assertEqual(datos['costo_unitario'],'8235')
        self.assertEqual(datos['base_cobro_unitario'],'9150')
        self.assertEqual(datos['subtotal_base'],'9150.00')
