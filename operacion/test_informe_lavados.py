from datetime import timedelta
from io import BytesIO
from pathlib import Path
import shutil,tempfile
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,Client
from django.urls import reverse
from django.utils import timezone
from .models import (Cliente,Tecnico,Emergencia,LavadoTanque,InformeLavado,TanqueInformeLavado,
    FotoInformeLavado,JornadaLavado,EventoLavado,ActividadTecnico,UsuarioCliente)
from .informes_lavado import operar
from inventario.models import MovimientoInventario


class InformeLavadosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.coord=U.objects.create_user('coord_lavado_compartido',password='prueba')
        cls.coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.supervisor=U.objects.create_user('supervisor_lavado_compartido')
        cls.supervisor.groups.add(Group.objects.get_or_create(name='GESTION_SUPERVISOR')[0])
        cls.gerente=U.objects.create_user('gerente_lavado_compartido')
        cls.gerente.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        cls.u1=U.objects.create_user('tecnico_uno_lavado')
        cls.u2=U.objects.create_user('tecnico_dos_lavado')
        cls.ajeno=U.objects.create_user('tecnico_ajeno_lavado')
        cls.t1=Tecnico.objects.create(user=cls.u1,nombre='NOMBRE INTERNO UNO',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.t2=Tecnico.objects.create(user=cls.u2,nombre='NOMBRE INTERNO DOS',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.ta=Tecnico.objects.create(user=cls.ajeno,nombre='AJENO',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.unidad=Cliente.objects.create(nombre='Unidad prueba informe lavado',tipo_contrato='PREVENTIVO',frecuencia_lavado=6)

    def setUp(self):
        self.hoy=timezone.localdate()
        self.servicio=Emergencia.objects.create(cliente=self.unidad,tecnico=self.t1,tipo_servicio='LAVADO',descripcion_falla='Lavado programado')
        self.p=LavadoTanque.objects.create(cliente=self.unidad,fecha_programada=self.hoy,servicio=self.servicio)
        self.p.tecnicos_asignados.set([self.t1,self.t2])
        self.i=InformeLavado.objects.create(programacion=self.p)
        self.tmp=tempfile.mkdtemp()
        self.fcam=FotoInformeLavado._meta.get_field('archivo');self.pcam=InformeLavado._meta.get_field('pdf')
        self.oldfoto=self.fcam.storage;self.oldpdf=self.pcam.storage
        self.fcam.storage=self.pcam.storage=FileSystemStorage(location=self.tmp)

    def tearDown(self):
        self.fcam.storage=self.oldfoto;self.pcam.storage=self.oldpdf;shutil.rmtree(self.tmp,ignore_errors=True)

    def op(self,accion,datos=None,user=None,files=None,version=None):
        self.i.refresh_from_db()
        return operar(self.i.pk,user or self.u1,self.i.version if version is None else version,accion,datos or {},files)

    def foto(self,etapa='ANTES',tanque=None):
        b=BytesIO();Image.new('RGB',(800,600),'#3488ac').save(b,format='JPEG')
        return self.op('foto',{'tanque_id':(tanque or self.tanque).pk,'etapa':etapa},files={'archivo':SimpleUploadedFile('original.jpg',b.getvalue(),content_type='image/jpeg')})

    def preparar(self):
        self.op('guardar',{'contacto':'Administración','ubicacion':'Medellín','procedimiento':'Trabajo de lavado realmente realizado.','observaciones':'Sin otras observaciones.'})
        self.op('tanque',{'tipo_agua':'POTABLE','torre':'Torre 1','tanque':'Tanque A','estado_inicial':'Sedimentos','trabajo_realizado':'Limpieza y desinfección registrada.','estado_final':'Intervención terminada.'})
        self.tanque=self.i.tanques.get()
        for etapa in ['ANTES','DURANTE','DESPUES']:self.foto(etapa)
        for t in [self.t1,self.t2]:self.op('jornada',{'tecnico':t.pk,'fecha':str(self.hoy),'llegada':'08:00','salida':'10:00'},user=self.coord)

    def test_equipo_dos_tecnicos_ve_un_solo_informe(self):
        for u in [self.u1,self.u2]:
            self.client.force_login(u)
            r=self.client.get(reverse('informe_lavado',args=[self.p.pk]))
            self.assertContains(r,'Informe compartido')
            self.assertEqual(r.context['informe'].pk,self.i.pk)
        self.assertEqual(InformeLavado.objects.count(),1)

    def test_panel_de_ambos_muestra_asignacion(self):
        for u in [self.u1,self.u2]:
            self.client.force_login(u)
            r=self.client.get(reverse('panel_tecnico'))
            self.assertContains(r,reverse('informe_lavado',args=[self.p.pk]))

    def test_tecnico_ajeno_no_consulta_ni_modifica(self):
        self.client.force_login(self.ajeno)
        self.assertEqual(self.client.get(reverse('informe_lavado',args=[self.p.pk])).status_code,403)
        with self.assertRaises(PermissionDenied):self.op('guardar',user=self.ajeno)

    def test_sin_programacion_no_se_reporta_por_formulario_generico(self):
        self.client.force_login(self.u1)
        r=self.client.post(reverse('nueva_actividad'),{'servicio':self.servicio.pk,'tipo_actividad':'LAVADO'})
        self.assertEqual(r.status_code,403)
        self.assertEqual(ActividadTecnico.objects.count(),0)

    def test_servicio_lavado_no_programado_no_se_activa(self):
        self.p.servicio=None;self.p.save(update_fields=['servicio'])
        self.client.force_login(self.u1)
        r=self.client.get(reverse('servicio_tecnico',args=[self.servicio.pk]))
        self.assertEqual(r.status_code,403)

    def test_futuro_no_se_habilita_al_tecnico(self):
        self.p.fecha_programada=self.hoy+timedelta(days=3);self.p.save(update_fields=['fecha_programada'])
        self.client.force_login(self.u1)
        self.assertEqual(self.client.get(reverse('informe_lavado',args=[self.p.pk])).status_code,403)
        with self.assertRaises(ValidationError):self.op('guardar')

    def test_no_crea_informe_nuevo_para_historico_ejecutado(self):
        self.i.delete();self.p.ejecutado=True;self.p.save(update_fields=['ejecutado'])
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse('informe_lavado',args=[self.p.pk])).status_code,403)
        self.assertEqual(InformeLavado.objects.count(),0)

    def test_externo_con_grupo_interno_no_accede(self):
        UsuarioCliente.objects.create(user=self.coord,cliente=self.unidad)
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse('informe_lavado',args=[self.p.pk])).status_code,403)

    def test_gerencia_consulta_sin_editar(self):
        self.client.force_login(self.gerente)
        r=self.client.get(reverse('informe_lavado',args=[self.p.pk]))
        self.assertEqual(r.status_code,200);self.assertFalse(r.context['puede_editar'])
        with self.assertRaises(PermissionDenied):self.op('guardar',user=self.gerente)

    def test_version_evitar_sobrescribir_companero(self):
        self.op('guardar',{'procedimiento':'Texto de uno'})
        with self.assertRaises(ValidationError):self.op('guardar',{'procedimiento':'Texto viejo'},user=self.u2,version=1)
        self.i.refresh_from_db();self.assertEqual(self.i.procedimiento,'Texto de uno')

    def test_responsable_registra_jornada_del_companero(self):
        self.op('jornada',{'tecnico':self.t2.pk,'fecha':str(self.hoy),'llegada':'08:00','salida':'10:00'})
        self.assertEqual(self.i.jornadas.get().tecnico,self.t2)

    def test_jornadas_no_futuras_ni_anteriores_a_programacion(self):
        for f in [self.hoy-timedelta(days=1),self.hoy+timedelta(days=1)]:
            with self.assertRaises(ValidationError):self.op('jornada',{'fecha':str(f),'llegada':'08:00','salida':'10:00'})

    def test_mismo_dia_actualiza_jornada_sin_duplicar(self):
        for llegada in ['08:00','09:00']:
            self.op('jornada',{'fecha':str(self.hoy),'llegada':llegada,'salida':'10:00'})
        self.assertEqual(self.i.jornadas.count(),1)

    def test_envio_exige_contenido(self):
        with self.assertRaises(ValidationError):self.op('enviar')
        self.p.refresh_from_db();self.assertFalse(self.p.ejecutado)

    def test_envio_exige_tres_etapas_por_cada_tanque(self):
        self.preparar()
        self.op('tanque',{'tipo_agua':'LLUVIA','torre':'Torre 2','tanque':'Tanque B','trabajo_realizado':'Limpieza','estado_final':'Terminado'})
        with self.assertRaises(ValidationError):self.op('enviar')
        self.assertEqual(ActividadTecnico.objects.count(),0)

    def test_envio_exige_jornada_de_todos_los_asignados(self):
        self.preparar();self.i.jornadas.filter(tecnico=self.t2).delete()
        with self.assertRaises(ValidationError):self.op('enviar')

    def test_envio_marca_programacion_y_una_actividad_por_tecnico_sin_inventario(self):
        self.preparar();movimientos=MovimientoInventario.objects.count()
        self.op('enviar');self.p.refresh_from_db();self.servicio.refresh_from_db();self.i.refresh_from_db()
        self.assertTrue(self.p.ejecutado);self.assertFalse(self.p.aprobado)
        self.assertEqual(self.i.estado,'REVISION');self.assertEqual(self.servicio.estado,'ATENDIDA')
        self.assertEqual(ActividadTecnico.objects.filter(servicio=self.servicio,enviado_en__isnull=False).count(),2)
        self.assertEqual(MovimientoInventario.objects.count(),movimientos)
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse('pdf_lavado',args=[self.p.pk])).status_code,404)

    def test_reeenvio_no_duplica_tiempos_y_no_suma_dos_lavados_al_indicador(self):
        self.preparar();self.op('enviar');self.op('devolver',{'motivo':'Complete la información.'},user=self.coord)
        self.op('enviar')
        self.assertEqual(ActividadTecnico.objects.count(),2)
        self.client.force_login(self.coord)
        r=self.client.get(reverse('tablero_lavados'),{'anio':self.hoy.year})
        self.assertEqual(r.context['ejecutados_anio'],1)

    def test_tecnico_no_aprueba(self):
        self.preparar();self.op('enviar')
        with self.assertRaises(PermissionDenied):self.op('aprobar')

    def test_devolver_exige_motivo(self):
        self.preparar();self.op('enviar')
        with self.assertRaises(ValidationError):self.op('devolver',user=self.coord)

    def test_pdf_aprobado_no_incluye_nombres_internos(self):
        from reportlab.platypus import Paragraph
        self.preparar();self.op('enviar')
        with patch('operacion.pdf_informe_lavado.Paragraph',wraps=Paragraph) as textos:
            self.op('aprobar',user=self.supervisor)
        texto=' '.join(str(c.args[0]) for c in textos.call_args_list)
        self.i.refresh_from_db();self.p.refresh_from_db()
        self.assertEqual(self.i.estado,'APROBADO');self.assertTrue(self.p.aprobado)
        self.assertFalse(self.p.publicado_cliente)
        with self.i.pdf.open('rb') as f:pdf=f.read()
        self.assertTrue(pdf.startswith(b'%PDF-'))
        for dato in ['NOMBRE INTERNO UNO','NOMBRE INTERNO DOS','tecnico_uno_lavado','coord_lavado_compartido','08:00']:
            self.assertNotIn(dato,texto)
        self.assertIn('Torre 1',texto);self.assertIn('ANTES DEL LAVADO',texto)
        self.client.force_login(self.coord)
        r=self.client.get(reverse('pdf_lavado',args=[self.p.pk]));self.assertEqual(r.status_code,200);self.assertTrue(b''.join(r.streaming_content))
        self.client.force_login(self.u1)
        self.assertEqual(self.client.get(reverse('pdf_lavado',args=[self.p.pk])).status_code,403)

    def test_aprobado_no_permite_cambiar_contenido(self):
        self.preparar();self.op('enviar');self.op('aprobar',user=self.coord)
        with self.assertRaises(ValidationError):self.op('guardar',{'procedimiento':'Otro texto'},user=self.coord)

    def test_foto_privada_no_accesible_por_ajeno(self):
        self.preparar();foto=self.tanque.fotos.first()
        self.client.force_login(self.ajeno)
        self.assertEqual(self.client.get(reverse('foto_lavado',args=[foto.pk])).status_code,403)
        self.client.force_login(self.u2)
        r=self.client.get(reverse('foto_lavado',args=[foto.pk]));self.assertEqual(r.status_code,200);self.assertTrue(b''.join(r.streaming_content))

    def test_archivo_falso_rechazado(self):
        self.preparar()
        with self.assertRaises(ValidationError):self.op('foto',{'tanque_id':self.tanque.pk,'etapa':'ANTES'},files={'archivo':SimpleUploadedFile('foto.jpg',b'no es imagen')})

    def test_no_se_adjunta_a_tanque_de_otro_informe(self):
        self.preparar()
        otro=LavadoTanque.objects.create(cliente=self.unidad,fecha_programada=self.hoy+timedelta(days=20))
        inf=InformeLavado.objects.create(programacion=otro)
        tanque=TanqueInformeLavado.objects.create(informe=inf,torre='Otra',tanque='Otro')
        with self.assertRaises(ValidationError):self.foto(tanque=tanque)

    def test_foto_retirable_sin_borrar_archivo_y_etapa_reordenable(self):
        self.preparar();f=self.tanque.fotos.first();ruta=f.archivo.path
        self.op('actualizar_foto',{'foto_id':f.pk,'etapa':'DESPUES','orden':'4','descripcion':'Nueva descripción'})
        f.refresh_from_db();self.assertEqual(f.orden,4);self.assertEqual(f.etapa,'DESPUES')
        self.op('retirar_foto',{'foto_id':f.pk});self.assertTrue(Path(ruta).exists())
        f.refresh_from_db();self.assertFalse(f.activa)

    def test_reprogramar_guarda_historial_y_conserva_fecha_original(self):
        self.client.force_login(self.supervisor)
        nueva=self.hoy+timedelta(days=2)
        self.client.post(reverse('gestionar_lavado',args=[self.p.pk]),{'accion':'reprogramar','fecha_reprogramada':str(nueva),'motivo_reprogramacion':'La unidad solicitó cambio'})
        self.p.refresh_from_db();self.assertEqual(self.p.fecha_vigente,nueva)
        self.assertEqual(self.p.fecha_programada,self.hoy)
        self.assertEqual(self.p.historial_lavado.get().datos['motivo'],'La unidad solicitó cambio')

    def test_reprogramar_no_si_hay_jornadas_reales(self):
        self.op('jornada',{'fecha':str(self.hoy),'llegada':'08:00','salida':'10:00'})
        self.client.force_login(self.coord)
        self.client.post(reverse('gestionar_lavado',args=[self.p.pk]),{'accion':'reprogramar','fecha_reprogramada':str(self.hoy+timedelta(days=2)),'motivo_reprogramacion':'Cambio'})
        self.p.refresh_from_db();self.assertEqual(self.p.fecha_vigente,self.hoy)

    def test_programar_asigna_dos_y_crea_un_servicio(self):
        unidad=Cliente.objects.create(nombre='Nueva unidad lavado',tipo_contrato='SIN_CONTRATO')
        self.client.force_login(self.coord)
        self.client.post(reverse('programar_lavado'),{'cliente':unidad.pk,'fecha_programada':str(self.hoy),'tecnicos':[self.t1.pk,self.t2.pk]})
        p=LavadoTanque.objects.get(cliente=unidad)
        self.assertEqual(p.tecnicos_asignados.count(),2)
        self.assertEqual(Emergencia.objects.filter(cliente=unidad).count(),1)

    def test_coordinador_no_puede_reasignar_retirando_participante_registrado(self):
        self.op('jornada',{'fecha':str(self.hoy),'llegada':'08:00','salida':'10:00'})
        self.client.force_login(self.coord)
        self.client.post(reverse('gestionar_lavado',args=[self.p.pk]),{'accion':'asignar','tecnicos':[self.t2.pk]})
        self.assertTrue(self.p.tecnicos_asignados.filter(pk=self.t1.pk).exists())

    def test_csrf(self):
        c=Client(enforce_csrf_checks=True);c.force_login(self.u1)
        r=c.post(reverse('informe_lavado',args=[self.p.pk]),{'accion':'guardar','version':1})
        self.assertEqual(r.status_code,403)

    def test_retirar_jornada_en_preparacion_solo_propia(self):
        self.op('jornada',{'fecha':str(self.hoy),'llegada':'08:00','salida':'10:00'})
        j=self.i.jornadas.get()
        with self.assertRaises(PermissionDenied):self.op('retirar_jornada',{'jornada_id':j.pk},user=self.u2)
        self.op('retirar_jornada',{'jornada_id':j.pk})
        self.assertEqual(self.i.jornadas.count(),0)

    def test_segundo_tecnico_tambien_tiene_pendiente_en_indicador(self):
        self.client.force_login(self.u2)
        r=self.client.get(reverse('panel_tecnico'))
        self.assertEqual(r.context['pendientes'],1)

    def test_companero_consulta_sin_formularios_de_reporte(self):
        self.client.force_login(self.u2)
        r=self.client.get(reverse('informe_lavado',args=[self.p.pk]))
        self.assertEqual(r.status_code,200)
        self.assertFalse(r.context['puede_editar'])
        self.assertNotContains(r,'Reportar ejecución y enviar a revisión')
        self.assertContains(r,'Vista de consulta')

    def test_companero_no_guarda_ni_envia_con_post_directo(self):
        for accion in ['guardar','jornada','foto','enviar']:
            with self.assertRaises(PermissionDenied):self.op(accion,user=self.u2)
        self.assertEqual(ActividadTecnico.objects.count(),0)
        self.p.refresh_from_db();self.assertFalse(self.p.ejecutado)

    def test_responsable_registra_a_ambos_y_envia_un_solo_servicio(self):
        self.preparar()
        for tecnico in [self.t1,self.t2]:
            self.op('jornada',{'tecnico':tecnico.pk,'fecha':str(self.hoy),'llegada':'08:00','salida':'11:00'},user=self.u1)
        self.op('enviar',user=self.u1)
        self.assertEqual(InformeLavado.objects.count(),1)
        self.assertEqual(Emergencia.objects.count(),1)
        self.assertEqual(ActividadTecnico.objects.filter(servicio=self.servicio).count(),2)

    def test_coordinador_elige_responsable_dentro_del_equipo(self):
        unidad=Cliente.objects.create(nombre='Unidad con responsable',tipo_contrato='SIN_CONTRATO')
        self.client.force_login(self.coord)
        self.client.post(reverse('programar_lavado'),{'cliente':unidad.pk,'fecha_programada':str(self.hoy),'tecnicos':[self.t1.pk,self.t2.pk],'responsable':self.t2.pk})
        p=LavadoTanque.objects.get(cliente=unidad)
        self.assertEqual(p.servicio.tecnico_id,self.t2.pk)
        self.assertEqual(p.tecnicos_asignados.count(),2)

    def test_responsable_ajeno_no_cambia_equipo(self):
        self.client.force_login(self.coord)
        self.client.post(reverse('gestionar_lavado',args=[self.p.pk]),{'accion':'asignar','tecnicos':[self.t1.pk],'responsable':self.ta.pk})
        self.assertEqual(self.p.tecnicos_asignados.count(),2)
        self.servicio.refresh_from_db();self.assertEqual(self.servicio.tecnico_id,self.t1.pk)

    def test_actualizar_presentacion_conserva_aprobacion_y_archivo_anterior(self):
        self.preparar();self.op('enviar');self.op('aprobar',user=self.coord)
        self.i.refresh_from_db();anterior=self.i.pdf.name;fecha=self.i.aprobado_en;usuario=self.i.aprobado_por_id
        self.op('actualizar_pdf',user=self.supervisor)
        self.i.refresh_from_db()
        self.assertEqual(self.i.estado,'APROBADO');self.assertEqual(self.i.aprobado_en,fecha)
        self.assertEqual(self.i.aprobado_por_id,usuario)
        self.assertNotEqual(self.i.pdf.name,anterior)
        self.assertTrue(self.i.pdf.storage.exists(anterior))
        self.assertTrue(self.p.historial_lavado.filter(accion='ACTUALIZAR_PDF').exists())

    def test_tecnico_no_actualiza_pdf_aprobado(self):
        self.preparar();self.op('enviar');self.op('aprobar',user=self.coord)
        with self.assertRaises(PermissionDenied):self.op('actualizar_pdf',user=self.u1)

    def test_no_actualiza_presentacion_sin_aprobar(self):
        with self.assertRaises(ValidationError):self.op('actualizar_pdf',user=self.coord)

    def test_tipo_de_agua_se_guarda_por_tanque(self):
        for tipo in ['TRATADA','LLUVIA','POTABLE']:
            self.op('tanque',{'torre':'Zona','tanque':tipo,'tipo_agua':tipo})
            self.assertEqual(self.i.tanques.get(tanque=tipo).tipo_agua,tipo)

    def test_tipo_de_agua_invalido_no_se_guarda(self):
        with self.assertRaises(ValidationError):self.op('tanque',{'torre':'Zona','tanque':'A','tipo_agua':'OTRA'})
        self.assertEqual(self.i.tanques.count(),0)

    def test_envio_exige_tipo_de_agua(self):
        self.preparar();self.tanque.tipo_agua='';self.tanque.save(update_fields=['tipo_agua'])
        with self.assertRaisesMessage(ValidationError,'tipo de agua'):self.op('enviar')

    def test_pdf_muestra_tipo_y_no_supone_potabilidad(self):
        from reportlab.platypus import Paragraph
        self.preparar();self.tanque.tipo_agua='LLUVIA';self.tanque.save(update_fields=['tipo_agua'])
        self.op('enviar')
        with patch('operacion.pdf_informe_lavado.Paragraph',wraps=Paragraph) as textos:self.op('aprobar',user=self.coord)
        contenido=' '.join(str(c.args[0]) for c in textos.call_args_list)
        self.assertIn('Agua lluvia',contenido);self.assertNotIn('almacenamiento de agua potable',contenido)

    def test_completar_tipo_historico_requiere_confirmacion_y_revisor(self):
        self.preparar();self.op('enviar');self.op('aprobar',user=self.coord)
        self.tanque.tipo_agua='';self.tanque.save(update_fields=['tipo_agua'])
        d={'tanque_id':self.tanque.pk,'tipo_agua':'TRATADA','confirmar_revision':'on'}
        with self.assertRaises(PermissionDenied):self.op('completar_tipo_agua',d,user=self.u1)
        with self.assertRaises(ValidationError):self.op('completar_tipo_agua',dict(d,confirmar_revision=''),user=self.coord)
        self.op('completar_tipo_agua',d,user=self.supervisor)
        self.tanque.refresh_from_db();self.i.refresh_from_db()
        self.assertEqual(self.tanque.tipo_agua,'TRATADA');self.assertEqual(self.i.estado,'APROBADO')
        self.assertEqual(self.i.aprobado_por_id,self.supervisor.pk)
        self.assertTrue(self.p.historial_lavado.filter(accion='COMPLETAR_TIPO_AGUA').exists())
