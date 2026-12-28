from datetime import date
from unittest.mock import patch
from urllib.parse import urlencode
from django.test import TestCase
from django.urls import reverse
from . import test_liquidacion_sencilla as fixtures


class RegresoLiquidacionTests(TestCase):
    setUp=fixtures.FlujoSimpleTests.setUp
    datos=fixtures.FlujoSimpleTests.datos

    def guardar(self,**cambios):
        d=self.datos(**cambios)
        p=self.client.post(self.nueva,d)
        self.assertFalse(p.context['form'].errors)
        d.update(accion='guardar',token=p.context['token'])
        return self.client.post(self.nueva,d)

    def esperado(self,mes):
        return reverse('gestion_humana:liquidacion_mensual')+'?'+urlencode({'mes':mes,'tecnico':self.tecnico.pk})

    @patch('gestion_humana.views_liquidacion.timezone.localdate',return_value=date(2026,12,28))
    def test_guardar_desde_matriz_regresa_a_diciembre_y_tecnico(self,_):
        p=self.guardar()
        self.assertRedirects(p,self.esperado('2026-12'))
        pagina=self.client.get(p.url)
        self.assertEqual(pagina.context['form'].cleaned_data['tecnico'],self.tecnico)
        self.assertEqual(pagina.context['form'].cleaned_data['mes'],date(2026,12,1))
        self.assertContains(pagina,'Por aprobar')

    def test_volver_al_mes_desde_revision_sin_filtros(self):
        p=self.client.get(self.nueva)
        self.assertEqual(p.context['regreso'],self.esperado('2026-12'))

    def test_fecha_28_pertenece_al_mes_siguiente_y_conserva_tecnico(self):
        p=self.guardar(fecha_entrada='2026-12-28',fecha_salida='2026-12-28')
        self.assertRedirects(p,self.esperado('2027-01'))

    def test_regreso_usa_fecha_y_tecnico_reales_no_filtros_desactualizados(self):
        self.nueva+='?mes=2027-01&tecnico=99999'
        p=self.guardar(fecha_entrada='2026-12-05',fecha_salida='2026-12-05')
        self.assertRedirects(p,self.esperado('2026-12'))
