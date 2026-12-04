from datetime import date
from unittest.mock import patch
from django.db import transaction
from django.test import TestCase
from operacion.forms import RemisionTecnicoForm
from operacion.models import Cliente, Emergencia, RemisionTecnico, SecuenciaRemision, Tecnico


class NumeracionRemisionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cliente = Cliente.objects.create(nombre="Unidad de prueba")
        cls.otro_cliente = Cliente.objects.create(nombre="Otra unidad")
        cls.tecnico = Tecnico.objects.create(nombre="Técnico de prueba", valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.otro_tecnico = Tecnico.objects.create(nombre="Otro técnico", valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.caso = Emergencia.objects.create(
            cliente=cls.cliente, tecnico=cls.tecnico, numero_caso="CASO-REM-1",
        )

    def crear(self, **kwargs):
        return RemisionTecnico.objects.create(
            tecnico=self.tecnico, cliente=self.cliente, servicio=self.caso, **kwargs,
        )

    def datos(self, **kwargs):
        datos = {
            "fecha": "2026-12-04T08:00", "servicio": str(self.caso.pk),
            "observaciones": "Prueba de numeración",
        }
        datos.update(kwargs)
        return datos

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_dos_remisiones_consecutivas(self, _fecha):
        primera, segunda = self.crear(), self.crear()
        self.assertEqual(primera.numero_remision, "REM-2026-000001")
        self.assertEqual(segunda.numero_remision, "REM-2026-000002")

    def test_guardar_existente_conserva_numero_historico(self):
        remision = self.crear(numero_remision="1003")
        remision.observaciones = "Se conserva el número original"
        remision.save()
        remision.refresh_from_db()
        self.assertEqual(remision.numero_remision, "1003")
        self.assertFalse(SecuenciaRemision.objects.exists())

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_no_renumera_remision_automatica_al_editar(self, _fecha):
        remision = self.crear()
        remision.save()
        self.assertEqual(remision.numero_remision, "REM-2026-000001")
        self.assertEqual(SecuenciaRemision.objects.get(pk=2026).ultimo, 1)

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_reconoce_consecutivo_preexistente(self, _fecha):
        self.crear(numero_remision="REM-2026-000041")
        self.crear(numero_remision="REM-2026-texto")
        self.assertEqual(self.crear().numero_remision, "REM-2026-000042")

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_omite_numero_ocupado_despues_de_iniciar_secuencia(self, _fecha):
        self.crear()
        self.crear(numero_remision="REM-2026-000002")
        self.assertEqual(self.crear().numero_remision, "REM-2026-000003")

    def test_reinicia_consecutivo_al_cambiar_anio(self):
        with patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 31)):
            anterior = self.crear()
        with patch("operacion.models.timezone.localdate", return_value=date(2027, 1, 1)):
            siguiente = self.crear()
        self.assertEqual(anterior.numero_remision, "REM-2026-000001")
        self.assertEqual(siguiente.numero_remision, "REM-2027-000001")

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_entrega_fallida_revierte_remision_y_consecutivo(self, _fecha):
        with self.assertRaisesMessage(ValueError, "Inventario insuficiente"):
            with transaction.atomic():
                self.crear()
                raise ValueError("Inventario insuficiente")
        self.assertFalse(RemisionTecnico.objects.exists())
        self.assertFalse(SecuenciaRemision.objects.exists())
        self.assertEqual(self.crear().numero_remision, "REM-2026-000001")

    def test_formulario_no_reserva_numero_al_abrir(self):
        formulario = RemisionTecnicoForm()
        self.assertTrue(formulario.fields["numero_remision"].disabled)
        self.assertFalse(SecuenciaRemision.objects.exists())

    @patch("operacion.models.timezone.localdate", return_value=date(2026, 12, 4))
    def test_ignora_numero_enviado_y_usa_datos_del_caso(self, _fecha):
        formulario = RemisionTecnicoForm(self.datos(
            numero_remision="NUMERO-MANIPULADO",
            cliente=str(self.otro_cliente.pk), tecnico=str(self.otro_tecnico.pk),
        ))
        self.assertTrue(formulario.is_valid(), formulario.errors)
        remision = formulario.save()
        self.assertEqual(remision.numero_remision, "REM-2026-000001")
        self.assertEqual(remision.servicio_id, self.caso.pk)
        self.assertEqual(remision.tecnico_id, self.tecnico.pk)
        self.assertEqual(remision.cliente_id, self.cliente.pk)

    def test_no_permite_entrega_sin_caso_aunque_haya_tecnico_y_cliente(self):
        formulario = RemisionTecnicoForm(self.datos(
            servicio="", tecnico=str(self.tecnico.pk), cliente=str(self.cliente.pk),
        ))
        self.assertFalse(formulario.is_valid())
        self.assertIn("servicio", formulario.errors)
        self.assertFalse(SecuenciaRemision.objects.exists())

    def test_no_permite_caso_sin_tecnico(self):
        caso = Emergencia.objects.create(cliente=self.cliente, numero_caso="CASO-SIN-TECNICO")
        formulario = RemisionTecnicoForm(self.datos(servicio=str(caso.pk)))
        self.assertFalse(formulario.is_valid())
        self.assertIn("servicio", formulario.errors)

    def test_rechaza_caso_inexistente(self):
        formulario = RemisionTecnicoForm(self.datos(servicio="999999999"))
        self.assertFalse(formulario.is_valid())
        self.assertIn("servicio", formulario.errors)


class EntregaNumeradaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, User
        from operacion.models import Accesorio
        from inventario.models import ProductoInventario
        from inventario.servicios import fijar_saldo_inicial
        cls.usuario = User.objects.create_user("coordinador_numeracion")
        cls.usuario.groups.add(Group.objects.create(name="GESTION_COORDINADOR"))
        cls.tecnico = Tecnico.objects.create(
            nombre="Técnico numeración", valor_hora_diurna=1, valor_hora_nocturna=1,
        )
        cls.cliente = Cliente.objects.create(nombre="Unidad numeración")
        cls.caso = Emergencia.objects.create(
            cliente=cls.cliente, tecnico=cls.tecnico, numero_caso="CASO-ENTREGA-1",
        )
        cls.accesorio = Accesorio.objects.create(codigo="NUM-01", descripcion="Válvula")
        cls.producto = ProductoInventario.objects.create(accesorio=cls.accesorio)
        fijar_saldo_inicial(producto=cls.producto, cantidad=10,
            precio_referencia=1, unidad_medida="UNID", usuario=cls.usuario)

    def setUp(self):
        self.client.force_login(self.usuario)

    def datos(self, **kwargs):
        datos = {
            "fecha": "2026-12-04T08:00", "servicio": str(self.caso.pk),
            "detalles-TOTAL_FORMS": "1", "detalles-INITIAL_FORMS": "0",
            "detalles-MIN_NUM_FORMS": "0", "detalles-MAX_NUM_FORMS": "50",
            "detalles-0-accesorio": str(self.accesorio.pk),
            "detalles-0-cantidad_entregada": "2", "detalles-0-cantidad_utilizada": "0",
            "detalles-0-cantidad_devuelta": "0",
        }
        datos.update(kwargs)
        return datos

    def test_entrega_crea_numero_vinculo_y_movimiento_de_inventario(self):
        from django.urls import reverse
        from inventario.models import ExistenciaInventario
        from inventario.integracion_operacion import obtener_ubicacion_tecnico
        from inventario.servicios import obtener_bodega_principal
        respuesta = self.client.post(reverse("nueva_remision"), self.datos())
        self.assertEqual(respuesta.status_code, 302)
        remision = RemisionTecnico.objects.get()
        self.assertRegex(remision.numero_remision, r"^REM-\d{4}-\d{6}$")
        self.assertEqual(remision.servicio_id, self.caso.pk)
        self.assertEqual(remision.entregado_por_id, self.usuario.pk)
        self.assertEqual(remision.tecnico_id, self.tecnico.pk)
        self.assertEqual(remision.cliente_id, self.cliente.pk)
        self.assertEqual(remision.detalles.count(), 1)
        self.assertEqual(ExistenciaInventario.objects.get(
            producto=self.producto, ubicacion=obtener_bodega_principal()).cantidad, 8)
        self.assertEqual(ExistenciaInventario.objects.get(
            producto=self.producto, ubicacion=obtener_ubicacion_tecnico(self.tecnico)).cantidad, 2)

    def test_stock_insuficiente_no_deja_remision_ni_consecutivo(self):
        from django.urls import reverse
        respuesta = self.client.post(reverse("nueva_remision"), self.datos(
            **{"detalles-0-cantidad_entregada": "100"}))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(RemisionTecnico.objects.exists())
        self.assertFalse(SecuenciaRemision.objects.exists())

    def test_caso_omitido_no_genera_entrega(self):
        from django.urls import reverse
        respuesta = self.client.post(reverse("nueva_remision"), self.datos(
            servicio="", tecnico=str(self.tecnico.pk), cliente=str(self.cliente.pk)))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(RemisionTecnico.objects.exists())
        self.assertFalse(SecuenciaRemision.objects.exists())
