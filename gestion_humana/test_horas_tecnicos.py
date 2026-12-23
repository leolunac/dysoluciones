from datetime import date, datetime, time, timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import TestCase, SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from operacion.models import ActividadTecnico, Cliente, Tecnico
from operacion.forms import ActividadTecnicoForm
from .clasificacion_horas import clasificar_horas
from .models import RevisionHorasTecnico
from .views_horas import marca_fuente


class ClasificacionTests(SimpleTestCase):
    def calcular(self, inicio, fin, contexto='CONTINUA', festivos=()):
        return clasificar_horas(datetime.fromisoformat(inicio), datetime.fromisoformat(fin), contexto, festivos)

    def test_lunes_divide_sin_cambiar_total(self):
        r=self.calcular('2026-12-21T15:30','2026-12-21T18:00')
        self.assertEqual(r['minutos'], {'NORMAL':60,'EXTENDIDO':90,'EMERGENCIA':0})
        self.assertEqual(r['minutos_reales'],150)

    def test_viernes_termina_a_las_cuatro(self):
        r=self.calcular('2026-12-18T15:00','2026-12-18T17:00')
        self.assertEqual(r['minutos']['NORMAL'],60)
        self.assertEqual(r['minutos']['EXTENDIDO'],60)

    def test_emergencia_minimo_dos_horas_sin_alterar_real(self):
        for dia in ('2026-12-18','2026-12-19','2026-12-20'):
            r=self.calcular(dia+'T18:00',dia+'T18:30','LLAMADO')
            self.assertEqual(r['minutos_reales'],30)
            self.assertEqual(r['minutos_emergencia_reconocidos'],120)

    def test_cruza_medianoche_y_minimo_una_sola_vez(self):
        r=self.calcular('2026-12-19T23:30','2026-12-20T01:00','LLAMADO')
        self.assertEqual(len(r['tramos']),2)
        self.assertEqual(r['minutos_emergencia_reconocidos'],120)

    def test_emergencia_larga_no_se_reduce(self):
        r=self.calcular('2026-12-20T10:00','2026-12-20T13:30','LLAMADO')
        self.assertEqual(r['minutos_emergencia_reconocidos'],210)

    def test_festivo_verificado_no_es_jornada_normal(self):
        r=self.calcular('2026-12-25T08:00','2026-12-25T09:00',festivos=[date(2026,12,25)])
        self.assertEqual(r['minutos']['NORMAL'],0)

    def test_horas_invalidas(self):
        for a,b in [('2026-12-21T10:00','2026-12-21T10:00'),('2026-12-21T10:00','2026-12-21T09:00'),('2026-12-21T10:00','2026-12-22T10:01')]:
            with self.assertRaises(ValueError): self.calcular(a,b)


class RevisionTests(TestCase):
    def setUp(self):
        self.usuario=get_user_model().objects.create_user(username='liquidadora')
        self.usuario.user_permissions.add(Permission.objects.get(codename='revisar_horas_tecnicos'))
        self.tecnico=Tecnico.objects.create(nombre='Prueba',telefono='',especialidad='',valor_hora_diurna=0,valor_hora_nocturna=0)
        self.cliente=Cliente.objects.create(nombre='Unidad prueba',direccion='',telefono_porteria='',administrador='',email='',tipo_contrato='SIN_CONTRATO')
        self.a=ActividadTecnico.objects.create(tecnico=self.tecnico,cliente=self.cliente,tipo_actividad='CORRECTIVO',fecha=date(2026,12,21),hora_llegada=time(16),hora_salida=time(19),modalidad_correctivo='EXTENDIDO',labor_realizada='Prueba',enviado_en=timezone.now(),numero_informe='COR-PRUEBA')
        self.url=reverse('gestion_humana:revisar_horas_tecnico',args=[self.a.pk])
        self.client.force_login(self.usuario)

    def datos(self,**cambios):
        d=dict(version=0,tarifa_auxilio=0,fuente=marca_fuente(self.a),fecha_entrada='2026-12-21',hora_entrada='16:30',fecha_salida='2026-12-21',hora_salida='17:30',contexto='CONTINUA',motivo='Ajuste de acuerdo con portería',verificacion='Vigilante de turno, consulta telefónica',confirmado='on',accion='guardar')
        d.update(cambios);return d

    def test_guarda_revision_preserva_informe_y_registra_actor(self):
        r=self.client.post(self.url,self.datos());self.assertEqual(r.status_code,302)
        self.a.refresh_from_db();self.assertEqual(self.a.hora_salida,time(19))
        self.assertEqual(self.a.modalidad_correctivo,'EXTENDIDO')
        rev=RevisionHorasTecnico.objects.get();self.assertEqual(rev.revisado_por,self.usuario)
        self.assertEqual(rev.reporte_original['hora_salida'],'19:00:00')
        self.assertEqual(rev.clasificacion['minutos_reales'],60)
        self.assertEqual(self.client.get(self.url).status_code,200)

    def test_reenvio_o_version_obsoleta_no_duplica(self):
        self.client.post(self.url,self.datos());r=self.client.post(self.url,self.datos())
        self.assertContains(r,'Cambió el informe')
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)

    def test_nueva_revision_conserva_anterior(self):
        self.client.post(self.url,self.datos());self.client.post(self.url,self.datos(version=1,hora_salida='18:00'))
        self.assertEqual(list(RevisionHorasTecnico.objects.values_list('version',flat=True)),[2,1])
        r=RevisionHorasTecnico.objects.first()
        with self.assertRaises(ValidationError): r.save()
        with self.assertRaises(ValidationError): r.delete()

    def test_no_autorizado_no_puede_leer_ni_postear(self):
        otro=get_user_model().objects.create_user(username='tecnico_sin_permiso')
        self.client.force_login(otro)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.assertEqual(self.client.post(self.url,self.datos()).status_code,403)
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_campos_requeridos_y_tiempos_invalidos(self):
        for cambio in [dict(motivo=''),dict(verificacion=''),dict(confirmado=''),dict(hora_salida='15:00'),dict(contexto='')]:
            self.assertEqual(self.client.post(self.url,self.datos(**cambio)).status_code,200)
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_vista_previa_no_guarda(self):
        self.assertContains(self.client.post(self.url,self.datos(accion='calcular')),'Vista previa sin guardar')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_fuente_cambiada_no_guarda(self):
        d=self.datos();ActividadTecnico.objects.filter(pk=self.a.pk).update(hora_salida=time(20))
        self.assertContains(self.client.post(self.url,d),'Cambió el informe')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_borrador_y_prueba_no_se_liquidan(self):
        for cambios in [dict(enviado_en=None),dict(enviado_en=timezone.now(),archivada_prueba_en=timezone.now())]:
            ActividadTecnico.objects.filter(pk=self.a.pk).update(**cambios)
            self.assertEqual(self.client.post(self.url,self.datos()).status_code,404)

    def test_listado_y_filtros_invalidos(self):
        url=reverse('gestion_humana:horas_tecnicos')
        self.assertContains(self.client.get(url),'COR-PRUEBA')
        self.assertEqual(self.client.get(url,{'desde':'no-fecha'}).status_code,200)

    def test_formulario_correctivo_guarda_modalidad(self):
        d=dict(tecnico=self.tecnico.pk,cliente=self.cliente.pk,tipo_actividad='CORRECTIVO',modalidad_correctivo='EMERGENCIA',fecha='2026-12-21',hora_llegada='18:00',hora_salida='19:00',labor_realizada='Reparación',resultado='OPERATIVO')
        f=ActividadTecnicoForm(d,exigir_envio=True)
        self.assertTrue(f.is_valid(),f.errors)
        self.assertEqual(f.save().modalidad_correctivo,'EMERGENCIA')
        d['modalidad_correctivo']='';f=ActividadTecnicoForm(d,exigir_envio=True)
        self.assertFalse(f.is_valid());self.assertIn('modalidad_correctivo',f.errors)
        d['tipo_actividad']='DIAGNOSTICO';f=ActividadTecnicoForm(d,exigir_envio=True)
        self.assertTrue(f.is_valid(),f.errors)


class PrecargaModalidadTests(TestCase):
    setUp = RevisionTests.setUp
    datos = RevisionTests.datos
    def test_precarga_tres_modalidades_del_tecnico(self):
        for modalidad, contexto in [('NORMAL','NORMAL'), ('EMERGENCIA','LLAMADO'), ('EXTENDIDO','CONTINUA')]:
            ActividadTecnico.objects.filter(pk=self.a.pk).update(modalidad_correctivo=modalidad)
            respuesta=self.client.get(self.url)
            self.assertEqual(respuesta.context['form']['contexto'].value(),contexto)
            self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_historico_sin_modalidad_no_inventa_seleccion(self):
        ActividadTecnico.objects.filter(pk=self.a.pk).update(modalidad_correctivo='')
        self.assertEqual(self.client.get(self.url).context['form']['contexto'].value(),'')

    def test_ultima_verificacion_prevalece_sin_cambiar_original(self):
        self.client.post(self.url,self.datos(contexto='LLAMADO'))
        respuesta=self.client.get(self.url)
        self.assertEqual(respuesta.context['form']['contexto'].value(),'LLAMADO')
        self.a.refresh_from_db()
        self.assertEqual(self.a.modalidad_correctivo,'EXTENDIDO')
        self.assertEqual(RevisionHorasTecnico.objects.get().reporte_original['modalidad'],'EXTENDIDO')

    def test_confirma_normal_y_conserva_reporte(self):
        ActividadTecnico.objects.filter(pk=self.a.pk).update(modalidad_correctivo='NORMAL',hora_llegada=time(9),hora_salida=time(10))
        self.a.refresh_from_db()
        respuesta=self.client.post(self.url,self.datos(contexto='NORMAL',hora_entrada='09:00',hora_salida='10:00'))
        self.assertEqual(respuesta.status_code,302)
        r=RevisionHorasTecnico.objects.get()
        self.assertEqual(r.get_contexto_display(),'Normal')
        self.assertEqual(r.clasificacion['minutos']['NORMAL'],60)
        self.assertEqual(r.clasificacion['minutos_emergencia_reconocidos'],0)

    def test_normal_fuera_de_jornada_pide_revision(self):
        respuesta=self.client.post(self.url,self.datos(contexto='NORMAL'))
        self.assertContains(respuesta,'fuera de la jornada normal')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)


class AccesoFacturacionHorasTests(TestCase):
    setUp = RevisionTests.setUp
    datos = RevisionTests.datos

    def setUp(self):
        RevisionTests.setUp(self)
        from django.contrib.auth.models import Group
        self.usuario.groups.add(Group.objects.get_or_create(name='GESTION_FACTURACION')[0])

    def test_facturacion_autorizada_revisa_sin_acceso_general_a_empleados(self):
        listado=self.client.get(reverse('gestion_humana:horas_tecnicos'))
        self.assertEqual(listado.status_code,200)
        self.assertEqual(listado.context['volver_nombre'],'gestion_comercial:panel')
        self.assertContains(listado,'Volver a Gestión Comercial')
        self.assertEqual(self.client.get(reverse('gestion_humana:panel')).status_code,403)
        self.assertEqual(self.client.post(self.url,self.datos()).status_code,302)

    def test_facturacion_sin_permiso_especifico_no_consulta_horas(self):
        self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get(reverse('gestion_humana:horas_tecnicos')).status_code,403)
        self.assertEqual(self.client.get(self.url).status_code,403)
