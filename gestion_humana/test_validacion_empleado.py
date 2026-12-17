from datetime import date
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from .forms import EmpleadoForm
from .models import Empleado, HistorialEmpleado
from operacion.models import Tecnico


class ValidacionEmpleadoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user('gestion_validacion_empleado')
        cls.usuario.groups.add(Group.objects.get_or_create(name='GESTION_HUMANA')[0])
        cls.ajeno = get_user_model().objects.create_user('ajeno_validacion_empleado')
        cls.tecnico = Tecnico.objects.create(nombre='Técnico validación', valor_hora_diurna=1, valor_hora_nocturna=1)

    def setUp(self):
        self.client.force_login(self.usuario)

    def datos(self, **cambios):
        datos = dict(tipo_empleado='ADMINISTRATIVO', tipo_documento='CC', numero_documento='VALIDACION-001', nombres='Persona', apellidos='Prueba', cargo='Auxiliar', fecha_ingreso='2026-12-17', estado='ACTIVO')
        datos.update(cambios)
        return datos

    def empleado(self):
        d=self.datos();d['fecha_ingreso']=date(2026,12,17)
        return Empleado.objects.create(**d, creado_por=self.usuario, actualizado_por=self.usuario)

    def resumen(self, respuesta, campo):
        self.assertEqual(respuesta.status_code,200)
        self.assertContains(respuesta,'No se guardó la información del empleado')
        self.assertContains(respuesta,'id="gh-resumen-errores" class="gh-resumen-errores" role="alert" tabindex="-1" >',html=False)
        self.assertContains(respuesta,'href="#id_'+campo+'"')

    def test_get_no_muestra_un_error_falso(self):
        r=self.client.get(reverse('gestion_humana:crear'))
        self.assertEqual(r.status_code,200)
        self.assertContains(r,'role="alert" tabindex="-1" hidden')

    def test_post_vacio_muestra_resumen_y_no_crea_registros(self):
        r=self.client.post(reverse('gestion_humana:crear'),{})
        self.resumen(r,'numero_documento')
        self.assertTrue(r.context['form'].is_bound)
        self.assertFalse(Empleado.objects.exists())

    def test_retiro_sin_ingreso_no_produce_error_500(self):
        r=self.client.post(reverse('gestion_humana:crear'), self.datos(fecha_ingreso='',fecha_retiro='2026-12-31'))
        self.resumen(r,'fecha_ingreso')
        self.assertIn('fecha_ingreso',r.context['form'].errors)
        self.assertFalse(Empleado.objects.exists())

    def test_ingreso_invalido_con_retiro_muestra_fecha_requerida(self):
        f=EmpleadoForm(self.datos(fecha_ingreso='fecha inválida',fecha_retiro='2026-12-31'))
        self.assertFalse(f.is_valid())
        self.assertIn('fecha_ingreso',f.errors)

    def test_retiro_anterior_al_ingreso_sigue_rechazado(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(fecha_retiro='2026-12-01'))
        self.resumen(r,'fecha_retiro')
        self.assertFalse(Empleado.objects.exists())

    def test_documento_duplicado_se_indica_sin_crear_otro_empleado(self):
        self.empleado()
        r=self.client.post(reverse('gestion_humana:crear'),self.datos())
        self.resumen(r,'numero_documento')
        self.assertEqual(Empleado.objects.count(),1)

    def test_tecnico_sin_perfil_muestra_el_campo_que_falta(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(tipo_empleado='TECNICO'))
        self.resumen(r,'tecnico')
        self.assertContains(r,'Seleccione el perfil técnico existente')
        self.assertFalse(Empleado.objects.exists())

    def test_administrativo_con_perfil_tecnico_muestra_incompatibilidad(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(tecnico=self.tecnico.pk))
        self.resumen(r,'tecnico')
        self.assertContains(r,'Un empleado administrativo no debe tener perfil técnico')

    def test_correo_invalido_conserva_los_datos_ingresados(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(correo_personal='correo sin dominio'))
        self.resumen(r,'correo_personal')
        self.assertContains(r,'value="Persona"')
        self.assertContains(r,'value="VALIDACION-001"')

    def test_foto_invalida_muestra_error_y_pide_seleccionarla_nuevamente(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(foto=SimpleUploadedFile('foto.png',b'contenido que no es imagen',content_type='image/png')))
        self.resumen(r,'foto')
        self.assertContains(r,'vuelva a elegir el archivo')
        self.assertFalse(Empleado.objects.exists())

    def test_creacion_valida_muestra_confirmacion_y_auditoria(self):
        r=self.client.post(reverse('gestion_humana:crear'),self.datos(),follow=True)
        self.assertContains(r,'Empleado registrado correctamente.')
        e=Empleado.objects.get(numero_documento='VALIDACION-001')
        self.assertEqual(e.creado_por,self.usuario)
        self.assertEqual(HistorialEmpleado.objects.filter(empleado=e,accion='Creación').count(),1)

    def test_edicion_invalida_conserva_la_ficha_original(self):
        e=self.empleado()
        r=self.client.post(reverse('gestion_humana:editar',args=[e.pk]),self.datos(nombres='',cargo='Otro cargo'))
        self.resumen(r,'nombres')
        e.refresh_from_db();self.assertEqual(e.cargo,'Auxiliar');self.assertEqual(e.nombres,'Persona')
        self.assertFalse(HistorialEmpleado.objects.exists())

    def test_fallo_de_auditoria_revierte_la_creacion(self):
        with patch('gestion_humana.views._auditar',side_effect=RuntimeError('Fallo simulado de auditoría')):
            with self.assertRaises(RuntimeError):self.client.post(reverse('gestion_humana:crear'),self.datos())
        self.assertFalse(Empleado.objects.exists())

    def test_fallo_de_auditoria_revierte_la_edicion(self):
        e=self.empleado()
        with patch('gestion_humana.views._auditar',side_effect=RuntimeError('Fallo simulado de auditoría')):
            with self.assertRaises(RuntimeError):self.client.post(reverse('gestion_humana:editar',args=[e.pk]),self.datos(cargo='Cargo nuevo'))
        e.refresh_from_db();self.assertEqual(e.cargo,'Auxiliar')

    def test_usuario_no_autorizado_no_guarda(self):
        self.client.force_login(self.ajeno)
        r=self.client.post(reverse('gestion_humana:crear'),self.datos())
        self.assertEqual(r.status_code,403)
        self.assertFalse(Empleado.objects.exists())
