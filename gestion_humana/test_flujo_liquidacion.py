from datetime import date,time
from urllib.parse import urlencode
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from operacion.models import ActividadTecnico,Tecnico
from . import test_liquidacion_sencilla as fixtures
from .models import RevisionHorasTecnico,ControlPagoHoras,EventoPagoHoras
from .control_pagos_horas import registrar_accion
from .flujo_liquidacion import siguiente_paso,url_mes


class FlujoLiquidacionGuiadoTests(TestCase):
    setUp=fixtures.FlujoSimpleTests.setUp
    datos=fixtures.FlujoSimpleTests.datos

    def otra(self,tecnico=None,dia=date(2026,12,22)):
        return ActividadTecnico.objects.create(tecnico=tecnico or self.tecnico,cliente=self.cliente,
            tipo_actividad='CORRECTIVO',fecha=dia,hora_llegada=time(17),hora_salida=time(18),
            modalidad_correctivo='EMERGENCIA',labor_realizada='Prueba',enviado_en=timezone.now(),
            numero_informe='COR-FLUJO-'+str(ActividadTecnico.objects.count()+1))

    def guardar(self,**cambios):
        d=self.datos(**cambios)
        p=self.client.post(self.nueva,d)
        self.assertFalse(p.context['form'].errors,p.context['form'].errors)
        d.update(accion='guardar',token=p.context['token'])
        return self.client.post(self.nueva,d)

    def aprobar(self,r):
        self.client.force_login(self.gerente)
        return self.client.post(reverse('gestion_humana:gestionar_pago_horas',args=[r.pk]),
            {'revision':r.pk,'accion':'APROBAR','confirmar':'on'})

    def url_atencion(self,a):
        return reverse('gestion_humana:liquidar_atencion',args=[a.pk])+'?'+urlencode({'mes':'2026-12','tecnico':a.tecnico_id})

    def test_guardar_con_permiso_de_aprobacion_abre_confirmacion_sin_aprobar(self):
        self.client.force_login(self.gerente)
        p=self.guardar()
        r=RevisionHorasTecnico.objects.get(actividad=self.a)
        esperado=reverse('gestion_humana:gestionar_pago_horas',args=[r.pk])+'?'+urlencode({'mes':'2026-12','tecnico':self.tecnico.pk})
        self.assertRedirects(p,esperado)
        self.assertEqual(ControlPagoHoras.objects.count(),0)
        sin_confirmar=self.client.post(esperado,{'revision':r.pk,'accion':'APROBAR'})
        self.assertEqual(sin_confirmar.status_code,200)
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_revisora_sin_permiso_sigue_otra_atencion_sin_aprobar(self):
        otra=self.otra()
        p=self.guardar()
        self.assertRedirects(p,self.url_atencion(otra))
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_terminado_tecnico_sigue_otro_del_mismo_periodo(self):
        otro=Tecnico.objects.create(nombre='Segundo técnico',telefono='',especialidad='',valor_hora_diurna=0,valor_hora_nocturna=0)
        otra=self.otra(tecnico=otro)
        self.otra(tecnico=otro,dia=date(2027,2,1))
        p=self.guardar()
        self.assertRedirects(p,self.url_atencion(otra))
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_aprobar_sigue_siguiente_atencion_del_mismo_tecnico(self):
        self.guardar();otra=self.otra();r=RevisionHorasTecnico.objects.get(actividad=self.a)
        p=self.aprobar(r)
        self.assertRedirects(p,self.url_atencion(otra))
        self.assertEqual(ControlPagoHoras.objects.get().estado,'APROBADO')
        self.assertEqual(EventoPagoHoras.objects.count(),1)

    def test_ultima_aprobacion_abre_consolidado_de_todos_sin_pagar(self):
        self.guardar();r=RevisionHorasTecnico.objects.get(actividad=self.a)
        p=self.aprobar(r)
        self.assertRedirects(p,url_mes(date(2026,12,1),consolidado=True))
        c=ControlPagoHoras.objects.get()
        self.assertEqual(c.estado,'APROBADO');self.assertIsNone(c.fecha_pago)

    def test_revision_terminada_deja_aprobaciones_a_persona_autorizada(self):
        p=self.guardar()
        self.assertRedirects(p,url_mes(date(2026,12,1),self.tecnico.pk))
        pagina=self.client.get(p.url)
        self.assertContains(pagina,'esperan aprobación')
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_no_avanza_como_terminado_si_falta_sueldo(self):
        otra=self.otra()
        p=self.guardar(contexto='CONTINUA')
        self.assertRedirects(p,url_mes(date(2026,12,1),self.tecnico.pk))
        r=RevisionHorasTecnico.objects.get(actividad=self.a)
        self.assertEqual(r.clasificacion['pago_liquidacion']['estado'],'PENDIENTE_SALARIO')
        self.assertEqual(RevisionHorasTecnico.objects.filter(actividad=otra).count(),0)

    def test_anular_aprobacion_abre_correccion_y_conserva_historial(self):
        self.guardar();r=RevisionHorasTecnico.objects.get(actividad=self.a)
        registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        self.client.force_login(self.gerente)
        p=self.client.post(reverse('gestion_humana:gestionar_pago_horas',args=[r.pk]),
            {'revision':r.pk,'accion':'ANULAR','motivo':'Corrección de prueba','confirmar':'on'})
        self.assertRedirects(p,self.url_atencion(self.a))
        self.assertEqual(EventoPagoHoras.objects.count(),2)

    def test_aprobados_pagados_y_archivados_no_reaparecen_en_cola(self):
        self.guardar();r=RevisionHorasTecnico.objects.get(actividad=self.a)
        registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        registrar_accion(self.gerente,self.a.pk,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Prueba')
        otra=self.otra();otra.archivada_prueba_en=timezone.now();otra.save()
        p=siguiente_paso(self.gerente,date(2026,12,1),self.tecnico.pk)
        self.assertTrue(p['fin']);self.assertEqual(p['pendientes_total'],0)

    def test_tras_revisar_normal_no_exige_importe_ni_aprobacion(self):
        otra=self.otra()
        p=self.guardar(contexto='NORMAL',hora_entrada='08:00',hora_salida='09:00')
        self.assertRedirects(p,self.url_atencion(otra))
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_permiso_de_revision_no_adquiere_permiso_de_aprobacion(self):
        self.guardar();r=RevisionHorasTecnico.objects.get(actividad=self.a)
        respuesta=self.client.post(reverse('gestion_humana:gestionar_pago_horas',args=[r.pk]),
            {'revision':r.pk,'accion':'APROBAR','confirmar':'on'})
        self.assertEqual(respuesta.status_code,403)
        self.assertEqual(ControlPagoHoras.objects.count(),0)
