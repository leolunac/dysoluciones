from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,Client
from django.urls import reverse
from . import test_informe_lavados as base_lavados
from .models import ActividadTecnico,InformeLavado,UsuarioCliente
from .modelos_informe_lavado import FirmaRevisor
from .firmas_lavados import firma_validada
from gestion_comercial.models import Liquidacion
from gestion_comercial.lavados_facturacion import guardar_liquidacion
from gestion_comercial.costeo_servicios import informes_validos


class FirmaFacturacionLavadosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        base_lavados.InformeLavadosTests.setUpTestData.__func__(cls)
        U=get_user_model()
        cls.fact=U.objects.create_user('fact_lavados',password='prueba')
        cls.fact.groups.add(Group.objects.get_or_create(name='GESTION_FACTURACION')[0])
        cls.aux=U.objects.create_user('aux_lavados')
        cls.aux.groups.add(Group.objects.get_or_create(name='GESTION_AUXILIAR')[0])
    op=base_lavados.InformeLavadosTests.op
    preparar=base_lavados.InformeLavadosTests.preparar
    foto=base_lavados.InformeLavadosTests.foto
    def setUp(self):
        base_lavados.InformeLavadosTests.setUp(self)
        self.anteriores=[]
        for field in [FirmaRevisor._meta.get_field('imagen'),InformeLavado._meta.get_field('firma_imagen')]:
            self.anteriores.append((field,field.storage));field.storage=FileSystemStorage(location=self.tmp)
    def tearDown(self):
        for field,storage in self.anteriores:field.storage=storage
        base_lavados.InformeLavadosTests.tearDown(self)
    def aprobar(self):
        self.preparar();self.op('enviar');self.op('aprobar',user=self.coord)
    def fin(self,accion='crear',datos=None,user=None,version=None):
        self.i.refresh_from_db()
        return guardar_liquidacion(self.i.pk,user or self.fact,self.i.version_liquidacion if version is None else version,accion,datos or {'concepto':'Lavado y desinfección de tanques','valor':'100000','iva':'19'})
    def imagen_firma(self):
        b=BytesIO();Image.new('RGBA',(400,120),(25,80,120,255)).save(b,format='PNG')
        return SimpleUploadedFile('firma.png',b.getvalue(),content_type='image/png')
    def perfil(self,user=None):
        return FirmaRevisor.objects.create(usuario=user or self.coord,nombre='Revisor Nombre Completo',cargo='Coordinador de Operaciones',imagen=firma_validada(self.imagen_firma()))

    def test_aprobacion_con_firma_conserva_copia(self):
        perfil=self.perfil();self.aprobar();self.i.refresh_from_db()
        self.assertEqual(self.i.firma_nombre,perfil.nombre);self.assertEqual(self.i.firma_cargo,perfil.cargo)
        self.assertTrue(self.i.firma_imagen);self.assertNotEqual(self.i.firma_imagen.name,perfil.imagen.name)
        antes=self.i.firma_imagen.name
        perfil.nombre='Otro nombre';perfil.imagen='';perfil.save()
        self.op('actualizar_pdf',user=self.coord);self.i.refresh_from_db()
        self.assertEqual(self.i.firma_nombre,'Revisor Nombre Completo');self.assertEqual(self.i.firma_imagen.name,antes)

    def test_sin_imagen_no_bloquea_aprobar(self):
        self.aprobar();self.i.refresh_from_db()
        self.assertTrue(self.i.firma_nombre);self.assertFalse(self.i.firma_imagen)

    def test_bloque_nombre_cargo_en_pdf(self):
        from reportlab.platypus import Paragraph
        self.perfil();self.preparar();self.op('enviar')
        with patch('operacion.pdf_informe_lavado.Paragraph',wraps=Paragraph) as textos:self.op('aprobar',user=self.coord)
        texto=' '.join(str(c.args[0]) for c in textos.call_args_list)
        self.assertIn('REVISADO Y APROBADO POR',texto);self.assertIn('Revisor Nombre Completo',texto)
        self.assertNotIn('NOMBRE INTERNO UNO',texto)

    def test_solo_autor_aprobacion_incorpora_su_firma(self):
        self.aprobar();self.perfil()
        with self.assertRaises(PermissionDenied):self.op('firmar_aprobado',{'confirmar_firma':'on'},user=self.supervisor)
        with self.assertRaises(ValidationError):self.op('firmar_aprobado',user=self.coord)
        self.op('firmar_aprobado',{'confirmar_firma':'on'},user=self.coord)
        self.i.refresh_from_db();self.assertTrue(self.i.firma_imagen)

    def test_perfil_solo_guarda_usuario_conectado(self):
        self.client.force_login(self.coord)
        self.client.post(reverse('mi_firma_lavados'),{'usuario':self.supervisor.pk,'nombre':'Nombre de revisión','cargo':'Coordinador','confirmar':'on','imagen':self.imagen_firma()})
        self.assertTrue(FirmaRevisor.objects.filter(usuario=self.coord).exists())
        self.assertFalse(FirmaRevisor.objects.filter(usuario=self.supervisor).exists())

    def test_tecnico_y_facturacion_no_cargan_firma_de_revisor(self):
        for u in [self.u1,self.fact]:
            self.client.force_login(u);self.assertEqual(self.client.get(reverse('mi_firma_lavados')).status_code,403)

    def test_firma_privada_solo_propietario(self):
        self.perfil();self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse('imagen_mi_firma_lavados')).status_code,404)
        self.client.force_login(self.coord)
        r=self.client.get(reverse('imagen_mi_firma_lavados'));self.assertEqual(r.status_code,200)
        self.assertTrue(b''.join(r.streaming_content))

    def test_firma_falsa_rechazada(self):
        with self.assertRaises(ValidationError):firma_validada(SimpleUploadedFile('firma.png',b'no imagen'))

    def test_solo_aprobados_en_bandeja(self):
        self.client.force_login(self.fact)
        r=self.client.get(reverse('gestion_comercial:lavados_para_liquidar'));self.assertEqual(len(r.context['pagina']),0)
        self.aprobar();r=self.client.get(reverse('gestion_comercial:lavados_para_liquidar'))
        self.assertEqual(len(r.context['pagina']),1)

    def test_dos_tecnicos_no_aparecen_dos_veces_para_cobrar(self):
        self.aprobar();self.assertEqual(ActividadTecnico.objects.count(),2)
        self.assertFalse(informes_validos().filter(servicio=self.servicio).exists())
        self.client.force_login(self.fact)
        r=self.client.get(reverse('gestion_comercial:lavados_para_liquidar'));self.assertEqual(len(r.context['pagina']),1)

    def test_sin_aprobar_no_crea_liquidacion(self):
        with self.assertRaises(ValidationError):self.fin()
        self.assertEqual(Liquidacion.objects.count(),0)

    def test_creacion_manual_y_doble_clic_no_duplica(self):
        self.aprobar();self.fin();self.i.refresh_from_db();pk=self.i.liquidacion_id
        self.fin(version=1)
        self.i.refresh_from_db();self.assertEqual(self.i.liquidacion_id,pk);self.assertEqual(Liquidacion.objects.count(),1)
        l=self.i.liquidacion;self.assertEqual(l.valor_sin_iva,Decimal('100000'))
        self.assertEqual(l.valor_iva,Decimal('19000'));self.assertEqual(l.valor_total,Decimal('119000'))
        self.assertEqual(l.informes_referencia.count(),2)

    def test_iva_cero_se_conserva_al_recalcular(self):
        self.aprobar();self.fin(datos={'concepto':'Lavado','valor':'100000','iva':'0'})
        self.i.refresh_from_db();l=self.i.liquidacion;l.recalcular_totales();l.refresh_from_db()
        self.assertEqual(l.valor_iva,0);self.assertEqual(l.valor_total,100000)

    def test_precio_invalido_no_crea_liquidacion(self):
        self.aprobar()
        for importe in ['-1','NaN','Infinity','0','10.001','999999999999.99']:
            with self.assertRaises(ValidationError):self.fin(datos={'concepto':'Lavado','valor':importe,'iva':'19'})
        self.assertEqual(Liquidacion.objects.count(),0)

    def test_tecnico_no_liquida(self):
        self.aprobar()
        with self.assertRaises(PermissionDenied):self.fin(user=self.u1)

    def test_otro_autor_no_edita(self):
        self.aprobar();self.fin()
        with self.assertRaises(PermissionDenied):self.fin('guardar',user=self.aux)

    def test_version_vieja_no_sobrescribe(self):
        self.aprobar();self.fin()
        with self.assertRaises(ValidationError):self.fin('guardar',version=1)

    def test_flujo_hasta_numero_factura(self):
        self.aprobar();self.fin();self.fin('enviar');self.fin('aprobar',user=self.coord)
        self.fin('facturacion',user=self.coord);self.fin('facturada',{'numero_factura':'FV-PRUEBA-1'})
        self.i.refresh_from_db();l=self.i.liquidacion
        self.assertEqual(l.estado,'FACTURADA');self.assertEqual(l.numero_factura,'FV-PRUEBA-1')
        with self.assertRaises(ValidationError):self.fin('guardar')
        self.assertEqual(Liquidacion.objects.count(),1)

    def test_facturacion_no_aprueba_y_no_registra_factura_anticipada(self):
        self.aprobar();self.fin();self.fin('enviar')
        with self.assertRaises(PermissionDenied):self.fin('aprobar')
        with self.assertRaises(ValidationError):self.fin('facturada',{'numero_factura':'FV'})

    def test_devolver_exige_motivo_y_permite_corregir(self):
        self.aprobar();self.fin();self.fin('enviar')
        with self.assertRaises(ValidationError):self.fin('devolver',{},self.coord)
        self.fin('devolver',{'motivo':'Revisar valor'},self.coord)
        self.fin('guardar',{'concepto':'Lavado ajustado','valor':'120000','iva':'19'})
        self.i.refresh_from_db();self.assertEqual(self.i.liquidacion.valor_total,Decimal('142800'))

    def test_numero_factura_obligatorio(self):
        self.aprobar();self.fin();self.fin('enviar');self.fin('aprobar',user=self.coord);self.fin('facturacion',user=self.coord)
        with self.assertRaises(ValidationError):self.fin('facturada',{'numero_factura':''})

    def test_pdf_aprobado_disponible_a_facturacion(self):
        self.aprobar();self.client.force_login(self.fact)
        r=self.client.get(reverse('pdf_lavado',args=[self.p.pk]));self.assertEqual(r.status_code,200)
        self.assertTrue(b''.join(r.streaming_content))

    def test_externo_no_se_convierte_en_facturacion_por_tener_grupo(self):
        UsuarioCliente.objects.create(user=self.fact,cliente=self.unidad)
        self.aprobar()
        with self.assertRaises(PermissionDenied):self.fin()

    def test_editor_antiguo_redirige_y_rechaza_post(self):
        self.aprobar();self.fin();self.i.refresh_from_db();self.client.force_login(self.aux)
        url=reverse('gestion_comercial:editar_liquidacion',args=[self.i.liquidacion_id])
        self.assertRedirects(self.client.get(url),reverse('gestion_comercial:liquidar_lavado',args=[self.i.pk]))
        self.assertEqual(self.client.post(url,{}).status_code,403)

    def test_formulario_cobro_acepta_facturacion(self):
        self.aprobar();self.client.force_login(self.fact)
        url=reverse('gestion_comercial:liquidar_lavado',args=[self.i.pk])
        self.assertEqual(self.client.get(url).status_code,200)
        r=self.client.post(url,{'accion':'crear','version':1,'concepto':'Lavado de tanque','valor':'100000','iva':'19'})
        self.assertEqual(r.status_code,302);self.i.refresh_from_db();self.assertIsNotNone(self.i.liquidacion_id)

    def test_csrf_perfil_y_liquidacion(self):
        self.aprobar();c=Client(enforce_csrf_checks=True);c.force_login(self.coord)
        self.assertEqual(c.post(reverse('mi_firma_lavados'),{}).status_code,403)
        c.force_login(self.fact)
        self.assertEqual(c.post(reverse('gestion_comercial:liquidar_lavado',args=[self.i.pk]),{}).status_code,403)

    def test_aprobado_sin_ejecucion_no_se_liquida(self):
        self.aprobar();self.p.ejecutado=False;self.p.save(update_fields=['ejecutado'])
        with self.assertRaises(ValidationError):self.fin()
        self.assertEqual(Liquidacion.objects.count(),0)

    def test_liquidacion_marcada_como_prueba_no_se_envia(self):
        self.aprobar();self.fin();self.i.refresh_from_db()
        Liquidacion.objects.filter(pk=self.i.liquidacion_id).update(es_prueba=True)
        with self.assertRaises(ValidationError):self.fin('enviar')

    def test_firma_ausente_en_disco_no_aprueba_silenciosamente(self):
        perfil=self.perfil();perfil.imagen='archivo_inexistente.png';perfil.save()
        self.preparar();self.op('enviar')
        with self.assertRaisesMessage(ValidationError,'firma'):self.op('aprobar',user=self.coord)
        self.i.refresh_from_db();self.assertEqual(self.i.estado,'REVISION')

    def test_gerencia_solo_consulta_aunque_la_liquidacion_ya_exista(self):
        self.aprobar();self.fin()
        with self.assertRaises(PermissionDenied):self.fin(user=self.gerente)
        self.i.refresh_from_db();self.assertEqual(self.i.liquidacion.estado,'BORRADOR')
