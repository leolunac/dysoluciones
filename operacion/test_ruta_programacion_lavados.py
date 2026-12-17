from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from .forms import NuevaLlamadaForm
from .models import Cliente, Emergencia, LavadoTanque


class RutaProgramacionLavadosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.coordinador = get_user_model().objects.create_user('coord_ruta_lavados')
        cls.coordinador.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.sin_permiso = get_user_model().objects.create_user('sin_permiso_ruta_lavados')
        cls.unidad = Cliente.objects.create(nombre='Unidad ruta lavados')

    def setUp(self):
        self.client.force_login(self.coordinador)

    def test_formulario_ofrece_programacion_y_no_lavado_independiente(self):
        r = self.client.get(reverse('nueva_llamada'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Ir a Programación de lavados')
        self.assertContains(r, reverse('tablero_lavados'))
        opciones = dict(r.context['form'].fields['tipo_servicio'].choices)
        self.assertNotIn('LAVADO', opciones)
        for tipo in ['EMERGENCIA', 'CORRECTIVO', 'GARANTIA', 'REVISION']:
            self.assertIn(tipo, opciones)

    def test_post_antiguo_de_lavado_redirige_sin_crear_registros(self):
        antes = (Emergencia.objects.count(), LavadoTanque.objects.count())
        r = self.client.post(reverse('nueva_llamada'), {
            'cliente': self.unidad.pk, 'tipo_servicio': 'LAVADO',
            'descripcion_falla': 'Lavado que debe programarse',
        })
        self.assertRedirects(r, reverse('tablero_lavados'), fetch_redirect_response=False)
        self.assertEqual(antes, (Emergencia.objects.count(), LavadoTanque.objects.count()))

    def test_formulario_directo_rechaza_lavado(self):
        form = NuevaLlamadaForm(data={'cliente': self.unidad.pk, 'tipo_servicio': 'LAVADO'})
        self.assertFalse(form.is_valid())
        self.assertIn('tipo_servicio', form.errors)

    def test_post_sin_permiso_no_crea_lavado_ni_redirige(self):
        self.client.force_login(self.sin_permiso)
        antes = Emergencia.objects.count()
        r = self.client.post(reverse('nueva_llamada'), {'tipo_servicio': 'LAVADO'})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Emergencia.objects.count(), antes)

    def test_correctivo_conserva_el_registro_habitual(self):
        datos = {
            'cliente': self.unidad.pk, 'tipo_servicio': 'CORRECTIVO',
            'persona_llama': 'Administración', 'telefono_llama': '3001234567',
            'recibido_por': 'Coordinación', 'prioridad': 'NORMAL',
            'descripcion_falla': 'Revisar equipo',
        }
        form = NuevaLlamadaForm(data=datos)
        self.assertTrue(form.is_valid(), form.errors)
        r = self.client.post(reverse('nueva_llamada'), datos)
        self.assertRedirects(r, '/centro-operaciones/', fetch_redirect_response=False)
        servicio = Emergencia.objects.get(cliente=self.unidad)
        self.assertEqual(servicio.tipo_servicio, 'CORRECTIVO')
        self.assertFalse(LavadoTanque.objects.filter(servicio=servicio).exists())
