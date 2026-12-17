from datetime import date, time, timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from .models import (Cliente, Tecnico, Emergencia, LavadoTanque, InformeLavado,
    ProgramacionMantenimientoPreventivo, EventoProgramacionPreventivo, ActividadTecnico, UsuarioCliente)
from .forms import ProgramacionPreventivoForm
from .views_programacion_mensual import visitas_del_mes, modificar_preventivo


class ProgramacionMensualTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.coord=U.objects.create_user('coordinador_mensual')
        cls.coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.supervisor=U.objects.create_user('supervisor_mensual')
        cls.supervisor.groups.add(Group.objects.get_or_create(name='GESTION_SUPERVISOR')[0])
        cls.gerente=U.objects.create_user('gerente_mensual')
        cls.gerente.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        cls.u1=U.objects.create_user('tecnico_mensual_1');cls.u2=U.objects.create_user('tecnico_mensual_2')
        cls.t1=Tecnico.objects.create(user=cls.u1,nombre='Técnico Uno',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.t2=Tecnico.objects.create(user=cls.u2,nombre='Técnico Dos',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.unidad=Cliente.objects.create(nombre='Unidad calendario mensual',frecuencia_lavado=6)

    def setUp(self):
        self.d=date(2026,12,17)
        self.p=ProgramacionMantenimientoPreventivo.objects.create(cliente=self.unidad,fecha_programada=self.d)
        self.client.force_login(self.coord)

    def datos(self,**kw):
        d=dict(mes=date(2026,12,1),fecha='programacion',tipo='',estado='',asignacion='',buscar='',tecnico=None)
        d.update(kw);return d

    def cambiar(self,accion='asignar',user=None,**datos):
        self.p.refresh_from_db()
        datos.setdefault('actualizado',self.p.actualizado.isoformat())
        return modificar_preventivo(self.p.pk,user or self.coord,accion,datos)

    def lavado(self,**kw):
        s=Emergencia.objects.create(cliente=self.unidad,tipo_servicio='LAVADO',tecnico=self.t1)
        d=dict(cliente=self.unidad,fecha_programada=self.d,servicio=s);d.update(kw)
        p=LavadoTanque.objects.create(**d);p.tecnicos_asignados.set([self.t1,self.t2]);return p

    def test_preventivo_se_programa_sin_tecnico_y_se_audita(self):
        r=self.client.post(reverse('programar_preventivo'),{'cliente':self.unidad.pk,'fecha_programada':'2027-01-14','observaciones':'Visita mensual'})
        self.assertEqual(r.status_code,302)
        p=ProgramacionMantenimientoPreventivo.objects.get(fecha_programada=date(2027,1,14))
        self.assertIsNone(p.tecnico_id);self.assertEqual(p.estado,'PROGRAMADO')
        self.assertEqual(p.eventos_programacion.get().accion,'PROGRAMAR')
        self.assertIn('mes=2027-01',r.url)
        self.assertIn('Sin asignar',str(p))

    def test_asignacion_posterior_conserva_una_sola_visita(self):
        n=ProgramacionMantenimientoPreventivo.objects.count()
        self.cambiar(tecnico=self.t1)
        self.p.refresh_from_db();self.assertEqual(self.p.tecnico_id,self.t1.pk)
        self.assertEqual(ProgramacionMantenimientoPreventivo.objects.count(),n)
        self.assertEqual(self.p.eventos_programacion.get().detalles['nombre_nuevo'],'Técnico Uno')

    def test_tecnico_no_puede_iniciar_programacion_sin_asignar(self):
        self.client.force_login(self.u1)
        r=self.client.get(reverse('iniciar_preventivo',args=[self.p.pk]))
        self.assertEqual(r.status_code,404)
        self.assertFalse(ActividadTecnico.objects.exists())

    def test_al_asignar_solo_el_responsable_puede_iniciarla(self):
        self.cambiar(tecnico=self.t1)
        self.client.force_login(self.u2)
        self.assertEqual(self.client.get(reverse('iniciar_preventivo',args=[self.p.pk])).status_code,404)
        self.client.force_login(self.u1)
        r=self.client.get(reverse('iniciar_preventivo',args=[self.p.pk]))
        self.assertEqual(r.status_code,302)
        self.p.refresh_from_db();self.assertEqual(self.p.estado,'EN_PROCESO')
        self.assertTrue(self.p.actividad_id)

    def test_no_reasigna_si_hay_trabajo_registrado(self):
        self.p.actividad=ActividadTecnico.objects.create(cliente=self.unidad,tecnico=self.t1,tipo_actividad='PREVENTIVO',fecha=self.d)
        self.p.save()
        with self.assertRaises(ValidationError):self.cambiar(tecnico=self.t2)
        self.assertFalse(self.p.eventos_programacion.exists())

    def test_no_reasigna_visitas_cerradas_o_en_revision(self):
        for estado in ['EN_PROCESO','PUBLICADO','CANCELADO','EJECUTADO','DEVUELTO','PENDIENTE_REVISION']:
            self.p.estado=estado;self.p.save()
            with self.subTest(estado=estado),self.assertRaises(ValidationError):self.cambiar(tecnico=self.t1)

    def test_reasignar_o_retirar_exige_motivo(self):
        self.cambiar(tecnico=self.t1)
        with self.assertRaises(ValidationError):self.cambiar(tecnico=self.t2)
        self.cambiar(tecnico=self.t2,motivo='Cambio de turno')
        with self.assertRaises(ValidationError):self.cambiar(tecnico=None)
        self.cambiar(tecnico=None,motivo='Equipo pendiente de confirmar')
        self.p.refresh_from_db();self.assertIsNone(self.p.tecnico_id)

    def test_no_asigna_tecnico_inactivo(self):
        self.t2.activo=False;self.t2.save()
        try:
            with self.assertRaises(ValidationError):self.cambiar(tecnico=self.t2)
        finally:self.t2.activo=True;self.t2.save()

    def test_version_anterior_no_sobrescribe_cambio(self):
        version=self.p.actualizado.isoformat();self.cambiar(tecnico=self.t1)
        with self.assertRaises(ValidationError):self.cambiar(tecnico=self.t2,motivo='Cambio',actualizado=version)
        self.p.refresh_from_db();self.assertEqual(self.p.tecnico_id,self.t1.pk)

    def test_reprogramar_conserva_fecha_inicial_e_historial(self):
        self.cambiar(accion='reprogramar',fecha=date(2027,1,4),hora=time(8),motivo='Solicitud de la unidad')
        self.p.refresh_from_db()
        self.assertEqual(self.p.fecha_programada,self.d)
        self.assertEqual(self.p.fecha_vigente,date(2027,1,4))
        self.assertEqual(self.p.estado,'REPROGRAMADO')
        self.assertEqual(self.p.eventos_programacion.get().detalles['fecha_anterior'],'2026-12-17')
        self.assertEqual(visitas_del_mes(self.datos()),[])
        self.assertEqual(len(visitas_del_mes(self.datos(mes=date(2027,1,1)))),1)

    def test_reprogramar_exige_motivo_y_fecha_valida(self):
        url=reverse('gestionar_preventivo_programado',args=[self.p.pk])
        r=self.client.post(url,{'accion':'reprogramar','actualizado':self.p.actualizado.isoformat(),'fecha':'no es fecha','motivo':''})
        self.assertEqual(r.status_code,200)
        self.p.refresh_from_db();self.assertEqual(self.p.fecha_vigente,self.d)
        self.assertFalse(self.p.eventos_programacion.exists())

    def test_gerencia_consulta_pero_no_modifica(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.get(reverse('programacion_mensual')).status_code,200)
        url=reverse('gestionar_preventivo_programado',args=[self.p.pk])
        r=self.client.get(url);self.assertEqual(r.status_code,200);self.assertNotContains(r,'Guardar asignación')
        self.assertEqual(self.client.post(url,{'accion':'asignar'}).status_code,403)

    def test_supervisor_puede_asignar(self):
        self.cambiar(user=self.supervisor,tecnico=self.t1)
        self.p.refresh_from_db();self.assertEqual(self.p.tecnico_id,self.t1.pk)

    def test_tecnico_no_consulta_calendario_interno(self):
        self.client.force_login(self.u1)
        self.assertEqual(self.client.get(reverse('programacion_mensual')).status_code,403)

    def test_externo_con_grupo_interno_no_consulta(self):
        u=get_user_model().objects.create_user('cliente_mensual')
        UsuarioCliente.objects.create(user=u,cliente=self.unidad)
        u.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('programacion_mensual')).status_code,403)

    def test_post_requiere_csrf(self):
        c=Client(enforce_csrf_checks=True);c.force_login(self.coord)
        self.assertEqual(c.post(reverse('gestionar_preventivo_programado',args=[self.p.pk]),{'accion':'asignar'}).status_code,403)

    def test_get_no_modifica_programaciones_ni_estados(self):
        antes=(self.p.actualizado,EventoProgramacionPreventivo.objects.count())
        r=self.client.get(reverse('programacion_mensual'),{'mes':'2026-12','vista':'lista'})
        self.assertEqual(r.status_code,200);self.assertContains(r,'Sin asignar')
        self.p.refresh_from_db();self.assertEqual((self.p.actualizado,EventoProgramacionPreventivo.objects.count()),antes)
        self.assertEqual(self.p.estado,'PROGRAMADO')

    def test_dos_tecnicos_de_lavado_cuentan_una_visita(self):
        self.lavado()
        r=self.client.get(reverse('programacion_mensual'),{'mes':'2026-12'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context['total'],2)
        self.assertEqual(sum(f['tipo']=='LAVADO' for f in r.context['filas']),1)
        self.assertEqual(r.context['ejecutados'],0)

    def test_filtra_tipo_asignacion_y_tecnico(self):
        self.lavado()
        self.assertEqual(len(visitas_del_mes(self.datos(asignacion='SIN'))),1)
        filas=visitas_del_mes(self.datos(tecnico=self.t2));self.assertEqual(len(filas),1);self.assertEqual(filas[0]['tipo'],'LAVADO')
        self.assertEqual(len(visitas_del_mes(self.datos(tipo='PREVENTIVO'))),1)
        self.assertEqual(visitas_del_mes(self.datos(buscar='No coincide')),[])

    def test_fecha_pasada_no_equivale_a_ejecutado(self):
        self.p.fecha_programada=timezone.localdate()-timedelta(days=5);self.p.save()
        filas=visitas_del_mes(self.datos(mes=self.p.fecha_programada.replace(day=1)))
        self.assertFalse(filas[0]['realizado']);self.assertTrue(filas[0]['vencido'])

    def test_ejecucion_en_otro_mes_se_consulta_por_fecha_real(self):
        lavado=self.lavado(ejecutado=True,fecha_ejecucion=date(2027,1,3))
        InformeLavado.objects.create(programacion=lavado,estado='REVISION')
        a=ActividadTecnico.objects.create(cliente=self.unidad,tecnico=self.t1,tipo_actividad='PREVENTIVO',fecha=date(2027,1,2))
        self.p.actividad=a;self.p.estado='PENDIENTE_REVISION';self.p.save()
        self.assertEqual(len(visitas_del_mes(self.datos(estado='EJECUTADO'))),2)
        self.assertEqual(visitas_del_mes(self.datos(fecha='ejecucion')),[])
        filas=visitas_del_mes(self.datos(mes=date(2027,1,1),fecha='ejecucion'))
        self.assertEqual(len(filas),2);self.assertEqual({f['fecha'] for f in filas},{date(2027,1,2),date(2027,1,3)})
        self.assertTrue(all(f['estado']=='REVISION' for f in filas))

    def test_cancelado_no_cuenta_como_pendiente_ni_ejecutado(self):
        self.p.estado='CANCELADO';self.p.save()
        r=self.client.get(reverse('programacion_mensual'),{'mes':'2026-12'})
        self.assertEqual(r.context['cancelados'],1);self.assertEqual(r.context['pendientes'],0);self.assertEqual(r.context['ejecutados'],0)

    def test_mes_invalido_no_muestra_todos_los_datos(self):
        r=self.client.get(reverse('programacion_mensual'),{'mes':'incorrecto'})
        self.assertEqual(r.status_code,200);self.assertTrue(r.context['form'].errors);self.assertEqual(r.context['total'],0)

    def test_calendario_domingo_a_sabado_y_febrero_bisiesto(self):
        self.p.fecha_programada=date(2028,2,29);self.p.save()
        r=self.client.get(reverse('programacion_mensual'),{'mes':'2028-02'})
        self.assertEqual(r.status_code,200)
        dias=[d for semana in r.context['semanas'] for d in semana]
        self.assertEqual(dias[0]['fecha'].weekday(),6)
        dia=next(d for d in dias if d['fecha']==date(2028,2,29));self.assertEqual(len(dia['visitas']),1)

    def test_notas_se_escapan_y_la_impresion_conserva_estados(self):
        self.p.observaciones='<script>alert(1)</script>';self.p.save()
        r=self.client.get(reverse('programacion_mensual'),{'mes':'2026-12','buscar':'Unidad','vista':'lista'})
        self.assertContains(r,'&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(r,'<script>alert(1)</script>')
        self.assertContains(r,'Imprimir / Guardar PDF')
        self.assertContains(r,'@page{size:landscape')
        self.assertContains(r,'Sin asignar')

    def test_post_asignacion_completa_redirige_al_mes_y_no_duplica(self):
        url=reverse('gestionar_preventivo_programado',args=[self.p.pk])
        r=self.client.post(url,{'accion':'asignar','actualizado':self.p.actualizado.isoformat(),'tecnico':self.t1.pk})
        self.assertEqual(r.status_code,302);self.assertIn('mes=2026-12',r.url)
        self.assertEqual(ProgramacionMantenimientoPreventivo.objects.count(),1)

    def test_formulario_mantiene_tecnicos_activos_y_sin_asignar(self):
        f=ProgramacionPreventivoForm()
        self.assertFalse(f.fields['tecnico'].required)
        self.assertIn(self.t1,f.fields['tecnico'].queryset)
