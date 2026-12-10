from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from operacion.models import Cliente
from gestion_comercial.models import Liquidacion, DetalleLiquidacion
from gestion_comercial.views import panel_gestion_comercial


class LiquidacionesPruebaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(
            username="admin_liquidaciones_prueba", is_superuser=True,
        )
        cls.cliente = Cliente.objects.create(
            nombre="Unidad validación", tipo_contrato="SIN_CONTRATO",
        )
        cls.real = Liquidacion.objects.create(
            cliente=cls.cliente, creado_por=cls.usuario,
            descripcion="Servicio real", estado="BORRADOR",
        )
        cls.anulada_real = Liquidacion.objects.create(
            cliente=cls.cliente, creado_por=cls.usuario,
            descripcion="Anulación real", estado="ANULADA",
        )
        cls.prueba = Liquidacion.objects.create(
            cliente=cls.cliente, creado_por=cls.usuario,
            descripcion="Ensayo", estado="ANULADA", es_prueba=True,
        )

    def contexto_panel(self):
        request = RequestFactory().get("/gestion-comercial/")
        request.user = self.usuario
        with patch("gestion_comercial.views.render", return_value=HttpResponse()) as render:
            panel_gestion_comercial(request)
        return render.call_args.args[2]

    def test_panel_oculta_prueba_y_conserva_anulada_real(self):
        contexto = self.contexto_panel()
        self.assertSetEqual(
            set(contexto["liquidaciones"].values_list("pk", flat=True)),
            {self.real.pk, self.anulada_real.pk},
        )
        self.assertEqual(contexto["total"], 2)

    def test_contadores_excluyen_pruebas_en_revision(self):
        Liquidacion.objects.filter(pk=self.prueba.pk).update(estado="REVISION")
        Liquidacion.objects.filter(pk=self.real.pk).update(estado="REVISION")
        self.assertEqual(self.contexto_panel()["revision"], 1)

    def test_descripcion_no_determina_si_es_prueba(self):
        Liquidacion.objects.filter(pk=self.real.pk).update(descripcion="PRUEBA de equipo reparado")
        self.assertIn(self.real, self.contexto_panel()["liquidaciones"])
        self.real.refresh_from_db()
        self.assertFalse(self.real.es_prueba)

    def test_marca_preserva_detalles_y_valores(self):
        detalle = DetalleLiquidacion.objects.create(
            liquidacion=self.real, tipo="MATERIAL", descripcion="Accesorio",
            cantidad=Decimal("2"), valor_unitario=Decimal("100"),
        )
        self.real.refresh_from_db()
        valor = self.real.valor_total
        Liquidacion.objects.filter(pk=self.real.pk).update(es_prueba=True)
        self.contexto_panel()
        self.real.refresh_from_db()
        self.assertEqual(self.real.valor_total, valor)
        self.assertTrue(DetalleLiquidacion.objects.filter(pk=detalle.pk).exists())
