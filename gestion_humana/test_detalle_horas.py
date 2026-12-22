from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import Permission
from django.utils import timezone
from . import test_horas_tecnicos as fixtures
from .models import RevisionHorasTecnico,ControlPagoHoras,EventoPagoHoras
from .control_pagos_horas import registrar_accion


class DetalleHorasTests(TestCase):
    setUp=fixtures.RevisionTests.setUp
    datos=fixtures.RevisionTests.datos

    def crear(self,**cambios):
        d=self.datos(salario_mensual='2100000',soporte_salario='Referencia de sueldo local')
        d.update(cambios)
        self.assertEqual(self.client.post(self.url,d).status_code,302)
        return RevisionHorasTecnico.objects.order_by('-version').first()

    def test_detalle_muestra_original_verificado_calculo_y_soporte(self):
        r=self.crear()
        respuesta=self.client.get(reverse('gestion_humana:detalle_horas',args=[r.pk]))
        self.assertEqual(respuesta.status_code,200)
        for texto in ('Lo reportado por el técnico','19:00:00','17:30','12500.00','Referencia de sueldo local','Vigilante de turno','No hay aprobación ni pago registrados'):
            self.assertContains(respuesta,texto)
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_historial_no_se_suma_y_destaca_version_consultada(self):
        antigua=self.crear();ultima=self.crear(version=1,hora_salida='18:30')
        respuesta=self.client.get(reverse('gestion_humana:detalle_horas',args=[ultima.pk]))
        self.assertContains(respuesta,'Versión 1')
        self.assertContains(respuesta,'25000.00')
        self.assertContains(respuesta,'12500.00')
        historica=self.client.get(reverse('gestion_humana:detalle_horas',args=[antigua.pk]))
        self.assertContains(historica,'Está consultando una versión histórica')

    def test_enlace_desde_matriz_y_regreso_conserva_filtros(self):
        r=self.crear()
        matriz=self.client.get(reverse('gestion_humana:tablero_horas'),{'tecnico':self.tecnico.pk})
        self.assertContains(matriz,'Ver detalle')
        self.assertContains(matriz,reverse('gestion_humana:detalle_horas',args=[r.pk]))
        respuesta=self.client.get(reverse('gestion_humana:detalle_horas',args=[r.pk]),{'tecnico':self.tecnico.pk,'desde':'2026-12-01','page':2})
        self.assertIn('tecnico=',respuesta.context['regreso'])
        self.assertIn('page=2',respuesta.context['regreso'])
        self.assertTrue(respuesta.context['regreso'].startswith(reverse('gestion_humana:tablero_horas')))

    def test_es_consulta_y_no_admite_post(self):
        r=self.crear();url=reverse('gestion_humana:detalle_horas',args=[r.pk])
        self.assertEqual(self.client.post(url,{'accion':'PAGAR'}).status_code,405)
        self.assertEqual(EventoPagoHoras.objects.count(),0)

    def test_permiso_y_no_encontrado(self):
        r=self.crear()
        self.assertEqual(self.client.get(reverse('gestion_humana:detalle_horas',args=[999999])).status_code,404)
        self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get(reverse('gestion_humana:detalle_horas',args=[r.pk])).status_code,403)

    def test_pago_muestra_estado_fecha_referencia_sin_modificar_registros(self):
        r=self.crear();self.usuario.user_permissions.add(Permission.objects.get(codename='gestionar_pagos_horas'))
        registrar_accion(self.usuario,self.a.pk,r.pk,'APROBAR')
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Referencia local del pago')
        respuesta=self.client.get(reverse('gestion_humana:detalle_horas',args=[r.pk]))
        self.assertContains(respuesta,'Referencia local del pago')
        self.assertContains(respuesta,'Pagado')
        self.assertEqual(EventoPagoHoras.objects.count(),2)
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
