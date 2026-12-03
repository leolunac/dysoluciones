from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, override_settings
from . import views_foto_perfil as vista


@override_settings(LOGIN_URL='/login/')
class FotoGestionHumanaTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.usuario = SimpleNamespace(pk=12, is_authenticated=True, is_active=True)
        self.modelo = patch.object(vista, 'Tecnico').start()
        self.externo = patch.object(vista, 'es_usuario_externo', return_value=False).start()
        self.addCleanup(patch.stopall)
        self.tecnico = SimpleNamespace(foto=None, ficha_empleado=None)
        self.modelo.objects.select_related.return_value.filter.return_value.first.return_value = self.tecnico

    def archivo(self, nombre, contenido):
        archivo = MagicMock()
        archivo.name = nombre
        archivo.storage.open.side_effect = lambda *a: BytesIO(contenido)
        return archivo

    def peticion(self, metodo='get', datos=None):
        request = getattr(self.factory, metodo)('/tecnico/mi-foto/', datos or {})
        request.user = self.usuario
        return request

    def leer(self, respuesta):
        try:
            return b''.join(respuesta.streaming_content)
        finally:
            respuesta.close()

    def test_prioriza_foto_privada_de_gestion_humana(self):
        privada = self.archivo('gestion_humana/empleado/foto.png', b'foto propia GH')
        anterior = self.archivo('tecnicos/perfiles/anterior.jpg', b'anterior')
        self.tecnico.ficha_empleado = SimpleNamespace(estado='ACTIVO', foto=privada)
        self.tecnico.foto = anterior
        response = vista.mi_foto_tecnico(self.peticion())
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertIn('private', response['Cache-Control'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(self.leer(response), b'foto propia GH')
        anterior.storage.open.assert_not_called()

    def test_no_ficha_usa_foto_anterior(self):
        self.tecnico.foto = self.archivo('tecnicos/perfiles/previa.jpg', b'previa')
        self.assertEqual(self.leer(vista.mi_foto_tecnico(self.peticion())), b'previa')

    def test_foto_gh_ausente_en_disco_usa_anterior(self):
        foto = self.archivo('gestion_humana/empleado/falta.png', b'')
        foto.storage.open.side_effect = FileNotFoundError
        self.tecnico.ficha_empleado = SimpleNamespace(estado='ACTIVO', foto=foto)
        self.tecnico.foto = self.archivo('tecnicos/perfiles/previa.jpg', b'previa')
        self.assertEqual(self.leer(vista.mi_foto_tecnico(self.peticion())), b'previa')

    def test_sin_fotos_devuelve_404_para_mostrar_iniciales(self):
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion())

    def test_otro_id_en_query_no_cambia_usuario_consultado(self):
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion(datos={'empleado_id': 99, 'user_id': 99}))
        self.modelo.objects.select_related.return_value.filter.assert_called_once_with(
            user=self.usuario, activo=True,
        )

    def test_sin_perfil_tecnico_no_accede(self):
        self.modelo.objects.select_related.return_value.filter.return_value.first.return_value = None
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion())

    def test_usuario_externo_o_inactivo_no_consulta_fotos(self):
        self.externo.return_value = True
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion())
        self.externo.return_value = False
        self.usuario.is_active = False
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion())
        self.modelo.objects.select_related.assert_not_called()

    def test_sin_sesion_redirige_al_login(self):
        request = self.peticion()
        request.user = AnonymousUser()
        self.assertEqual(vista.mi_foto_tecnico(request).status_code, 302)
        self.modelo.objects.select_related.assert_not_called()

    def test_post_no_admitido(self):
        self.assertEqual(vista.mi_foto_tecnico(self.peticion('post')).status_code, 405)

    def test_empleado_retirado_no_expone_su_foto_gh(self):
        foto = self.archivo('gestion_humana/empleado/foto.png', b'privada')
        self.tecnico.ficha_empleado = SimpleNamespace(estado='RETIRADO', foto=foto)
        with self.assertRaises(Http404):
            vista.mi_foto_tecnico(self.peticion())
        foto.storage.open.assert_not_called()
