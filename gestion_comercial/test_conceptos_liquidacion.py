from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import include, path
from django.utils import timezone
from operacion.models import Cliente, Tecnico, ActividadTecnico, Accesorio, AccesorioActividad
from inventario.models import MovimientoInventario
from .models import Liquidacion, RevisionConceptoLiquidacion, DetalleLiquidacion, RevisionMaterialUtilizado
from .conceptos_liquidacion import guardar_concepto, contexto_concepto, inicial_concepto, informes_de_liquidacion
from .views_conceptos import guardar_concepto_coordinador


def pagina(request, **kwargs):
    return HttpResponse('OK')


urlpatterns = [path('', include(([
    path('<int:liquidacion_id>/editar/', pagina, name='editar_liquidacion'),
    path('<int:liquidacion_id>/concepto/', guardar_concepto_coordinador, name='guardar_concepto_coordinador'),
], 'gestion_comercial'), namespace='gestion_comercial'))]


@override_settings(ROOT_URLCONF=__name__)
class ConceptosLiquidacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.coord = U.objects.create_user('coordinador_conceptos')
        cls.fact = U.objects.create_user('facturacion_conceptos')
        cls.ger = U.objects.create_user('gerencia_conceptos')
        cls.tecnico_user = U.objects.create_user('tecnico_conceptos')
        cls.coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.fact.groups.add(Group.objects.get_or_create(name='GESTION_FACTURACION')[0])
        cls.ger.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        cls.cliente = Cliente.objects.create(nombre='Unidad conceptos', tipo_contrato='SIN_CONTRATO')
        cls.otra = Cliente.objects.create(nombre='Otra unidad conceptos', tipo_contrato='SIN_CONTRATO')
        cls.tecnico = Tecnico.objects.create(user=cls.tecnico_user, nombre='Técnico conceptos', telefono='1', especialidad='Bombas', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.informe = ActividadTecnico.objects.create(cliente=cls.cliente, tecnico=cls.tecnico,
            diagnostico='Fuga en conexión', labor_realizada='Cambio de codo y prueba', numero_informe='COR-CONCEPTO-1', enviado_en=timezone.now())
        cls.liq = Liquidacion.objects.create(cliente=cls.cliente, descripcion='Concepto inicial', creado_por=cls.fact, estado='REVISION')

    def datos(self, **cambios):
        datos = dict(version=0, informes=[str(self.informe.pk)], diagnostico='Se encontró fuga en el codo',
                     trabajo='Se sustituyó el codo y se verificó ausencia de fugas.', motivo='Aclarar la redacción para facturación')
        datos.update(cambios)
        return datos

    def guardar(self, **cambios):
        return guardar_concepto(self.liq.pk, self.coord, self.datos(**cambios))

    def test_guarda_revision_con_autor_fecha_y_original_intacto(self):
        _, _, ok = self.guardar()
        self.assertTrue(ok)
        self.liq.refresh_from_db(); self.informe.refresh_from_db()
        self.assertEqual(self.liq.concepto_revisado_por, self.coord)
        self.assertIsNotNone(self.liq.concepto_revisado_en)
        self.assertEqual(self.informe.diagnostico, 'Fuga en conexión')
        self.assertEqual(self.informe.labor_realizada, 'Cambio de codo y prueba')
        self.assertEqual(self.liq.descripcion, 'Concepto inicial')
        h = self.liq.historial_concepto.get()
        self.assertEqual(h.informes_originales[0]['trabajo'], 'Cambio de codo y prueba')
        self.assertEqual(list(self.liq.informes_referencia.all()), [self.informe])

    def test_segunda_revision_conserva_texto_anterior(self):
        self.guardar(); h = self.liq.historial_concepto.get()
        self.guardar(version=h.pk, trabajo='Redacción final')
        self.assertEqual(self.liq.historial_concepto.count(), 2)
        nuevo = self.liq.historial_concepto.first()
        self.assertEqual(nuevo.trabajo_anterior, self.datos()['trabajo'])
        self.assertEqual(nuevo.trabajo_nuevo, 'Redacción final')

    def test_version_vieja_no_sobrescribe_otra_revision(self):
        self.guardar()
        _, form, ok = self.guardar(trabajo='Edición desactualizada')
        self.assertFalse(ok); self.assertIn('otra sesión', str(form.non_field_errors()))
        self.assertEqual(self.liq.historial_concepto.count(), 1)

    def test_facturacion_gerencia_tecnico_no_editan(self):
        for user in [self.fact, self.ger, self.tecnico_user]:
            with self.subTest(user=user.username), self.assertRaises(PermissionDenied):
                guardar_concepto(self.liq.pk, user, self.datos())
        self.assertFalse(RevisionConceptoLiquidacion.objects.exists())

    def test_creador_coordinador_no_revisa_su_propia_liquidacion(self):
        self.liq.creado_por = self.coord; self.liq.save(update_fields=['creado_por'])
        with self.assertRaises(PermissionDenied): self.guardar()

    def test_solo_estado_revision_admite_guardado(self):
        for estado in ['BORRADOR', 'DEVUELTA', 'APROBADA', 'LISTA_FACTURAR', 'FACTURADA', 'ANULADA']:
            Liquidacion.objects.filter(pk=self.liq.pk).update(estado=estado)
            with self.subTest(estado=estado), self.assertRaises(PermissionDenied): self.guardar()

    def test_usuario_inactivo_no_edita(self):
        self.coord.is_active = False
        with self.assertRaises(PermissionDenied): self.guardar()

    def test_informe_de_otro_cliente_se_rechaza(self):
        otro = ActividadTecnico.objects.create(cliente=self.otra, tecnico=self.tecnico, labor_realizada='Otro', enviado_en=timezone.now())
        _, form, ok = self.guardar(informes=[str(otro.pk)])
        self.assertFalse(ok); self.assertIn('informes', form.errors)
        self.assertFalse(RevisionConceptoLiquidacion.objects.exists())

    def test_borrador_de_informe_no_se_admite(self):
        ActividadTecnico.objects.filter(pk=self.informe.pk).update(enviado_en=None)
        _, form, ok = self.guardar()
        self.assertFalse(ok); self.assertIn('informes', form.errors)

    def test_textos_y_motivo_son_obligatorios(self):
        for campo in ['diagnostico', 'trabajo', 'motivo']:
            _, form, ok = self.guardar(**{campo: '   '})
            self.assertFalse(ok); self.assertIn(campo, form.errors)
        self.assertFalse(RevisionConceptoLiquidacion.objects.exists())

    def test_liquidacion_sin_materiales_permite_referencia_explicita(self):
        self.guardar()
        self.assertEqual(list(informes_de_liquidacion(self.liq)), [self.informe])

    def test_informe_de_materiales_aparece_y_no_se_desvincula(self):
        accesorio = Accesorio.objects.create(codigo='CONC-1', descripcion='Codo conceptos')
        consumo = AccesorioActividad.objects.create(actividad=self.informe, accesorio=accesorio, cantidad=1)
        detalle = DetalleLiquidacion.objects.create(liquidacion=self.liq, tipo='MATERIAL', descripcion='Codo', cantidad=1, valor_unitario=100)
        RevisionMaterialUtilizado.objects.create(consumo=consumo, estado='FACTURAR', detalle_liquidacion=detalle,
            descripcion_snapshot='Codo', cantidad_snapshot=1)
        self.assertEqual(list(informes_de_liquidacion(self.liq)), [self.informe])
        self.assertEqual(inicial_concepto(self.liq)['diagnostico'], 'Fuga en conexión')
        self.guardar(informes=[])
        self.assertEqual(list(self.liq.informes_referencia.all()), [self.informe])

    def test_guardado_no_cambia_importes_ni_movimientos(self):
        antes = MovimientoInventario.objects.count()
        valor = self.liq.valor_total
        self.guardar(); self.liq.refresh_from_db()
        self.assertEqual(self.liq.valor_total, valor)
        self.assertEqual(MovimientoInventario.objects.count(), antes)

    def test_fallo_de_historial_revierte_revision(self):
        with patch.object(RevisionConceptoLiquidacion.objects, 'create', side_effect=RuntimeError('fallo')):
            with self.assertRaises(RuntimeError): self.guardar()
        self.liq.refresh_from_db()
        self.assertEqual(self.liq.trabajo_revisado, '')
        self.assertFalse(self.liq.informes_referencia.exists())

    def test_facturacion_consulta_original_y_revision_sin_formulario(self):
        self.guardar(); self.liq.refresh_from_db()
        contexto = {'liquidacion': self.liq, **contexto_concepto(self.liq, self.fact)}
        html = render_to_string('gestion_comercial/_concepto_coordinador.html', contexto)
        self.assertIn('Cambio de codo y prueba', html)
        self.assertIn(self.datos()['trabajo'], html)
        self.assertNotIn('Guardar concepto revisado', html)
        self.assertEqual(self.liq.concepto_para_facturacion, self.datos()['trabajo'])

    def test_original_no_se_interpreta_como_html(self):
        ActividadTecnico.objects.filter(pk=self.informe.pk).update(labor_realizada='<script>alert(1)</script>')
        self.guardar(); self.liq.refresh_from_db()
        html = render_to_string('gestion_comercial/_concepto_coordinador.html', {'liquidacion':self.liq, **contexto_concepto(self.liq,self.fact)})
        self.assertNotIn('<script>', html); self.assertIn('&lt;script&gt;', html)

    def test_endpoint_rechaza_get(self):
        r = RequestFactory().get('/concepto/'); r.user = self.coord
        self.assertEqual(guardar_concepto_coordinador(r, self.liq.pk).status_code, 405)

    def test_endpoint_post_redirige_tras_guardado(self):
        r = RequestFactory().post('/concepto/', self.datos()); r.user = self.coord
        r.session = {}; r._messages = FallbackStorage(r)
        self.assertEqual(guardar_concepto_coordinador(r, self.liq.pk).status_code, 302)
        self.assertEqual(RevisionConceptoLiquidacion.objects.count(), 1)

    def test_pantalla_edicion_recibe_original_y_concepto(self):
        from .views import editar_liquidacion
        self.guardar(); self.liq.refresh_from_db()
        r = RequestFactory().get('/editar/'); r.user = self.fact
        with patch('gestion_comercial.views.render', return_value=HttpResponse()) as render:
            editar_liquidacion(r, self.liq.pk)
        contexto = render.call_args.args[2]
        self.assertEqual(list(contexto['informes_concepto']), [self.informe])
        self.assertFalse(contexto['puede_revisar_concepto'])
        self.assertEqual(contexto['liquidacion'].trabajo_revisado, self.datos()['trabajo'])

    def test_aprobacion_cierra_edicion_del_concepto(self):
        from .views import aprobar_liquidacion
        self.guardar()
        r = RequestFactory().post('/aprobar/'); r.user = self.coord
        self.assertEqual(aprobar_liquidacion(r, self.liq.pk).status_code, 302)
        self.liq.refresh_from_db()
        self.assertEqual(self.liq.estado, 'APROBADA')
        with self.assertRaises(PermissionDenied):
            self.guardar(version=self.liq.historial_concepto.first().pk)

    def test_endpoint_muestra_errores_sin_cambiar_estado(self):
        r = RequestFactory().post('/concepto/', self.datos(trabajo='')); r.user = self.coord
        with patch('django.shortcuts.render', return_value=HttpResponse(status=400)) as render:
            respuesta = guardar_concepto_coordinador(r, self.liq.pk)
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('trabajo', render.call_args.args[2]['form_concepto'].errors)
        self.assertFalse(RevisionConceptoLiquidacion.objects.exists())
