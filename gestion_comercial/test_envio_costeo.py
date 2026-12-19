from types import SimpleNamespace
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from . import views_costeo as vistas


class EnvioCosteoTests(SimpleTestCase):
    def peticion(self, datos=None, usuario='facturacion'):
        request=RequestFactory().post('/gestion-comercial/21/costeo/estado/',datos or {})
        request.user=SimpleNamespace(username=usuario,is_authenticated=True)
        return request

    def ejecutar(self, request, error=None):
        liq=SimpleNamespace(pk=21,get_estado_display=lambda:'Borrador')
        with patch.object(vistas,'exigir_consulta') as consulta, \
             patch.object(vistas,'cambiar_estado',side_effect=error) as cambiar, \
             patch.object(vistas,'get_object_or_404',return_value=liq), \
             patch.object(vistas,'messages'), \
             patch.object(vistas,'redirect',return_value=HttpResponse(status=302)), \
             patch.object(vistas,'render_costeo') as render:
            render.side_effect=lambda request,liq,**kwargs:HttpResponse(kwargs['error_revision'],status=kwargs['status'])
            response=vistas.estado_costeo(request,21)
            return response,cambiar,render

    def test_accion_explicita_conserva_version_y_usuario(self):
        request=self.peticion({'accion':'enviar','version':'4'})
        response,cambiar,_=self.ejecutar(request)
        self.assertEqual(response.status_code,302)
        cambiar.assert_called_once_with(21,request.user,'4','enviar','','')

    def test_no_infiere_una_accion_ausente(self):
        response,cambiar,_=self.ejecutar(self.peticion({'version':'4'}))
        self.assertEqual(response.status_code,400)
        cambiar.assert_not_called()

    def test_rechaza_acciones_desconocidas(self):
        response,cambiar,_=self.ejecutar(self.peticion({'accion':'eliminar','version':'4'}))
        self.assertEqual(response.status_code,400)
        cambiar.assert_not_called()

    def test_error_de_alcance_se_muestra_junto_a_las_acciones(self):
        error=ValidationError('Confirme la revisión de cotización, contrato y alcance de lo que se cobrará.')
        response,_,render=self.ejecutar(self.peticion({'accion':'enviar','version':'4'}),error)
        self.assertEqual(response.status_code,409)
        self.assertIn('Falta confirmar el alcance',response.content.decode())
        self.assertIn('error_revision',render.call_args.kwargs)

    def test_permiso_denegado_muestra_la_sesion_real_y_conserva_403(self):
        response,cambiar,_=self.ejecutar(self.peticion({'accion':'enviar','version':'4'},'coordinador'),PermissionDenied())
        self.assertEqual(response.status_code,403)
        self.assertIn('coordinador',response.content.decode())
        self.assertIn('Borrador',response.content.decode())
        cambiar.assert_called_once()

    def test_conflicto_de_version_no_se_oculta(self):
        response,_,_=self.ejecutar(self.peticion({'accion':'enviar','version':'3'}),ValidationError('La liquidacion cambio en otra sesion.'))
        self.assertEqual(response.status_code,409)
        self.assertIn('otra sesion',response.content.decode())

    def test_get_no_cambia_el_estado(self):
        request=RequestFactory().get('/gestion-comercial/21/costeo/estado/')
        request.user=SimpleNamespace(username='facturacion',is_authenticated=True)
        with patch.object(vistas,'cambiar_estado') as cambiar:
            response=vistas.estado_costeo(request,21)
        self.assertEqual(response.status_code,405)
        cambiar.assert_not_called()

    def test_no_se_elude_el_permiso_de_consulta(self):
        with patch.object(vistas,'exigir_consulta',side_effect=PermissionDenied()), \
             patch.object(vistas,'cambiar_estado') as cambiar:
            with self.assertRaises(PermissionDenied):
                vistas.estado_costeo(self.peticion({'accion':'enviar','version':'4'}),21)
            cambiar.assert_not_called()


class DestinosFormularioCosteoTests(SimpleTestCase):
    def test_guardado_tiene_destino_explicito_tras_error_de_estado(self):
        from html.parser import HTMLParser
        from pathlib import Path
        from django.conf import settings
        class Formularios(HTMLParser):
            def __init__(self):
                super().__init__(); self.formularios=[]
            def handle_starttag(self,tag,attrs):
                if tag == 'form': self.formularios.append(dict(attrs))
        archivo=Path(settings.BASE_DIR)/'templates'/'gestion_comercial'/'costeo_detalle.html'
        parser=Formularios();parser.feed(archivo.read_text(encoding='utf-8'))
        editor=next(f for f in parser.formularios if f.get('id')=='form-costeo')
        self.assertIn('gestion_comercial:detalle_costeo',editor['action'])
        for form in parser.formularios:
            self.assertTrue(form.get('action'), 'Todos los formularios deben tener destino explicito.')
            if form.get('class') == 'form-estado':
                self.assertIn('gestion_comercial:estado_costeo',form['action'])
            else:
                self.assertIn('gestion_comercial:detalle_costeo',form['action'])


class AvisosVisiblesCosteoTests(SimpleTestCase):
    def test_confirmacion_aparece_una_vez_dentro_de_revision(self):
        from pathlib import Path
        from datetime import date
        from django.conf import settings
        from django.template import Engine, Context, Library
        from django.contrib.messages.storage.base import Message
        from django.contrib.messages import constants
        directorio=Path(settings.BASE_DIR)/'templates'/'gestion_comercial'
        fuentes={f'gestion_comercial/{n}':(directorio/n).read_text(encoding='utf-8')
                 for n in ('costeo_base.html','costeo_detalle.html')}
        fuentes['gestion_comercial/_concepto_coordinador.html']=''
        engine=Engine(loaders=[('django.template.loaders.locmem.Loader',fuentes)],libraries={'l10n':'django.templatetags.l10n'})
        lib=Library()
        @lib.simple_tag
        def identidad_sesion_sigob(**kwargs):return ''
        engine.template_libraries['identidad_sigob']=lib
        usuario=SimpleNamespace(username='facturacion',get_full_name=lambda:'')
        liq=SimpleNamespace(pk=21,cliente=SimpleNamespace(nombre='Prueba'),get_estado_display=lambda:'Lista para facturar',estado='LISTA_FACTURAR',creado_por=usuario,fecha_actualizacion=None,observaciones_revision='',numero_factura='')
        c=SimpleNamespace(servicio=SimpleNamespace(numero_caso='EM-TEST'),informe_origen=SimpleNamespace(numero_informe='COR-TEST'),modalidad='COSTOS',configuracion=SimpleNamespace(nombre='Prueba',vigente_desde=date(2026,12,15)),reglas_snapshot={},origen_snapshot=[],costo_total=0,costo_cobrable=0,base_cobro_total=0,version=1,cotizacion_id=None)
        texto='Liquidacion enviada a facturacion correctamente.'
        contexto=Context(dict(liquidacion=liq,costeo=c,usuario_accion='facturacion',origen_vigente=True,puede_editar=False,messages=[Message(constants.SUCCESS,texto)]))
        with patch('django.urls.reverse',return_value='/destino/'):
            html=engine.get_template('gestion_comercial/costeo_detalle.html').render(contexto)
        self.assertEqual(html.count(texto),1)
        self.assertGreater(html.index(texto),html.index('id="revision-facturacion"'))
        self.assertIn('id="avisos-estado"',html)
        self.assertIn('role="status"',html)

    def test_confirmacion_de_envio_es_especifica(self):
        request=RequestFactory().post('/gestion-comercial/21/costeo/estado/',{'accion':'enviar','version':'4'})
        request.user=SimpleNamespace(username='facturacion',is_authenticated=True)
        with patch.object(vistas,'exigir_consulta'),patch.object(vistas,'cambiar_estado'), \
             patch.object(vistas,'messages') as mensajes,patch.object(vistas,'redirect',return_value=HttpResponse(status=302)):
            response=vistas.estado_costeo(request,21)
        self.assertEqual(response.status_code,302)
        mensajes.success.assert_called_once_with(request,'Liquidacion enviada a revision correctamente.')
