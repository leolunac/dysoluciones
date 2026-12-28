from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms.widgets import FILE_INPUT_CONTRADICTION
from .models import Empleado,ContratoLaboral,AfiliacionSeguridadSocial,CertificacionEmpleado,DocumentoEmpleado
from .storage import almacenamiento_privado
from .admin_widgets import ArchivoPrivadoAdminWidget


class FichaSalarioArchivosTests(TestCase):
    def setUp(self):
        self.u=get_user_model().objects.create_superuser(username='admin_archivos_prueba',email='test@example.invalid',password='prueba')
        self.e=Empleado.objects.create(numero_documento='PRUEBA-FICHA',nombres='Empleado',apellidos='Prueba',cargo='Administrativo',fecha_ingreso=timezone.localdate()-timedelta(days=300),creado_por=self.u,actualizado_por=self.u,foto='gestion_humana/foto_privada.png')
        self.client.force_login(self.u)

    def contrato(self,**cambios):
        d=dict(empleado=self.e,tipo='INDEFINIDO',fecha_inicio=timezone.localdate()-timedelta(days=100),cargo='Administrativo',salario=Decimal('2100000'),documento='gestion_humana/contrato_privado.pdf',creado_por=self.u)
        d.update(cambios);return ContratoLaboral.objects.create(**d)

    def test_admin_abre_empleado_con_foto_sin_pedir_url_publica(self):
        url=reverse('admin:gestion_humana_empleado_change',args=[self.e.pk])
        with patch.object(almacenamiento_privado,'url',side_effect=AssertionError('No debe solicitar una URL pública')):
            r=self.client.get(url)
        self.assertEqual(r.status_code,200)
        self.assertContains(r,'Consultar archivo protegido')
        self.assertContains(r,reverse('gestion_humana:descargar_archivo',args=['foto',self.e.pk]))
        self.assertNotContains(r,'/media/gestion_humana/')

    def test_admin_abre_archivos_de_todos_los_modelos_privados(self):
        c=self.contrato()
        a=AfiliacionSeguridadSocial.objects.create(empleado=self.e,tipo='EPS',entidad='Prueba',soporte='gestion_humana/eps_privada.pdf',creado_por=self.u)
        cert=CertificacionEmpleado.objects.create(empleado=self.e,tipo='OTRO',nombre='Certificado de prueba',soporte='gestion_humana/curso_privado.pdf',creado_por=self.u)
        doc=DocumentoEmpleado.objects.create(empleado=self.e,tipo='OTRO',nombre='Documento de prueba',archivo='gestion_humana/documento_privado.pdf',creado_por=self.u)
        for obj,tipo in [(c,'contrato'),(a,'afiliacion'),(cert,'certificacion'),(doc,'documento')]:
            with patch.object(almacenamiento_privado,'url',side_effect=AssertionError('URL pública prohibida')):
                r=self.client.get(reverse('admin:gestion_humana_'+obj._meta.model_name+'_change',args=[obj.pk]))
            self.assertEqual(r.status_code,200)
            self.assertContains(r,reverse('gestion_humana:descargar_archivo',args=[tipo,obj.pk]))

    def test_descarga_conserva_restriccion_y_storage_sigue_privado(self):
        u=get_user_model().objects.create_user(username='sin_gestion_humana')
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('gestion_humana:descargar_archivo',args=['foto',self.e.pk])).status_code,403)
        with self.assertRaises(ValueError):almacenamiento_privado.url('gestion_humana/foto_privada.png')

    def test_widget_sin_archivo_y_limpieza_no_cambian(self):
        w=ArchivoPrivadoAdminWidget()
        self.assertFalse(w.is_initial(None))
        self.assertIn('type="file"',w.render('foto',None))
        self.assertIs(w.value_from_datadict({'foto-clear':'on'},{},'foto'),False)
        archivo=SimpleUploadedFile('nueva.png',b'prueba',content_type='image/png')
        self.assertIs(w.value_from_datadict({}, {'foto':archivo},'foto'),archivo)
        self.assertIs(w.value_from_datadict({'foto-clear':'on'},{'foto':archivo},'foto'),FILE_INPUT_CONTRADICTION)

    def test_ficha_muestra_sueldo_del_contrato_vigente_y_no_lo_duplica(self):
        c=self.contrato()
        r=self.client.get(reverse('gestion_humana:detalle',args=[self.e.pk]))
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context['contrato_vigente'].pk,c.pk)
        self.assertContains(r,'Sueldo del contrato activo vigente')
        self.assertContains(r,'Sueldo mensual:')
        self.e.refresh_from_db();c.refresh_from_db()
        self.assertFalse(hasattr(self.e,'salario'))
        self.assertEqual(c.salario,Decimal('2100000'))

    def test_ficha_no_presenta_contrato_futuro_o_vencido_como_actual(self):
        c=self.contrato(fecha_inicio=timezone.localdate()+timedelta(days=1))
        url=reverse('gestion_humana:detalle',args=[self.e.pk])
        r=self.client.get(url)
        self.assertIsNone(r.context['contrato_vigente'])
        self.assertContains(r,'No hay contrato activo que cubra la fecha actual')
        c.fecha_inicio=timezone.localdate()-timedelta(days=20);c.fecha_fin=timezone.localdate()-timedelta(days=1);c.save()
        self.assertIsNone(self.client.get(url).context['contrato_vigente'])

    def test_sin_sueldo_no_se_presume_cero(self):
        self.contrato(salario=None)
        self.assertContains(self.client.get(reverse('gestion_humana:detalle',args=[self.e.pk])),'El contrato vigente no tiene sueldo registrado')

    def test_actualizacion_del_contrato_se_refleja_en_ficha(self):
        c=self.contrato();c.salario=Decimal('2300000');c.save()
        r=self.client.get(reverse('gestion_humana:detalle',args=[self.e.pk]))
        self.assertEqual(r.context['contrato_vigente'].salario,Decimal('2300000'))

    def test_permiso_de_verificar_horas_no_abre_ficha_laboral(self):
        u=get_user_model().objects.create_user(username='facturacion_solo_horas')
        u.user_permissions.add(Permission.objects.get(codename='revisar_horas_tecnicos'))
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('gestion_humana:detalle',args=[self.e.pk])).status_code,403)
