from datetime import date
from io import StringIO
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from operacion.archivo_actividades import preparar_archivo_actividades, aplicar_archivo_actividades
from operacion.models import (ActividadTecnico, Accesorio, AccesorioActividad, Cliente,
    DetalleRemision, Emergencia, RecepcionDevolucionRemision, RemisionTecnico, Tecnico,
    UsuarioCliente)
from inventario.models import ExistenciaInventario, MovimientoInventario, ProductoInventario
from inventario.servicios import fijar_saldo_inicial
from inventario.integracion_operacion import registrar_entrega_remision, registrar_consumo_actividad


class ArchivoActividadesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser("admin_archivo", "admin@example.com", "prueba")
        cls.coordinador = User.objects.create_user("coord_archivo")
        cls.coordinador.groups.add(Group.objects.create(name="GESTION_COORDINADOR"))
        cls.cliente = Cliente.objects.create(nombre="Unidad archivo")
        cls.tecnico = Tecnico.objects.create(nombre="Técnico archivo",
            valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.caso = Emergencia.objects.create(cliente=cls.cliente, tecnico=cls.tecnico,
            numero_caso="CASO-ARCHIVO-1")
        cls.remision = RemisionTecnico.objects.create(numero_remision="REM-PRUEBA-ARCHIVO",
            tecnico=cls.tecnico, cliente=cls.cliente, servicio=cls.caso, entregado_por=cls.admin)
        cls.accesorio = Accesorio.objects.create(codigo="ARCH-01", descripcion="Accesorio archivo")
        cls.producto = ProductoInventario.objects.create(accesorio=cls.accesorio)
        fijar_saldo_inicial(producto=cls.producto, cantidad=10, precio_referencia=1,
            unidad_medida="UNID", usuario=cls.admin)
        cls.detalle = DetalleRemision.objects.create(remision=cls.remision,
            accesorio=cls.accesorio, cantidad_entregada=3)
        registrar_entrega_remision(cls.remision, cls.admin)
        cls.prueba = ActividadTecnico.objects.create(tecnico=cls.tecnico, cliente=cls.cliente,
            servicio=cls.caso, remision=cls.remision, labor_realizada="Actividad de prueba",
            fecha=date(2026, 10, 8), enviado_en=timezone.now())
        cls.uso = AccesorioActividad.objects.create(actividad=cls.prueba,
            accesorio=cls.accesorio, detalle_remision=cls.detalle, cantidad=1)
        cls.detalle.actualizar_utilizado_desde_informes()
        registrar_consumo_actividad(cls.uso, cls.admin)
        cls.real = ActividadTecnico.objects.create(tecnico=cls.tecnico, cliente=cls.cliente,
            labor_realizada="Actividad real posterior", fecha=date(2026, 12, 4))

    def archivar(self):
        _, huella = preparar_archivo_actividades([self.prueba.pk], self.admin)
        return aplicar_archivo_actividades([self.prueba.pk], self.admin, huella)

    def test_vista_previa_no_modifica_registros(self):
        registros, huella = preparar_archivo_actividades([self.prueba.pk], self.admin)
        self.assertEqual([r["id"] for r in registros], [self.prueba.pk])
        self.assertEqual(len(huella), 64)
        self.prueba.refresh_from_db()
        self.assertIsNone(self.prueba.archivada_prueba_en)

    def test_archiva_solo_ids_indicados_y_registra_usuario_fecha(self):
        self.assertEqual(self.archivar(), 1)
        self.prueba.refresh_from_db(); self.real.refresh_from_db()
        self.assertIsNotNone(self.prueba.archivada_prueba_en)
        self.assertEqual(self.prueba.archivada_prueba_por_id, self.admin.pk)
        self.assertIsNone(self.real.archivada_prueba_en)

    def test_no_modifica_consumos_remisiones_inventario_ni_contenido(self):
        modelos = [AccesorioActividad, DetalleRemision, RemisionTecnico,
            RecepcionDevolucionRemision, ExistenciaInventario, MovimientoInventario, Emergencia]
        antes = {m: list(m.objects.order_by("pk").values()) for m in modelos}
        campos = [f.attname for f in ActividadTecnico._meta.fields
            if not f.name.startswith("archivada_prueba_")]
        actividad_antes = ActividadTecnico.objects.values(*campos).get(pk=self.prueba.pk)
        self.archivar()
        self.assertEqual(actividad_antes,
            ActividadTecnico.objects.values(*campos).get(pk=self.prueba.pk))
        for modelo in modelos:
            self.assertEqual(antes[modelo], list(modelo.objects.order_by("pk").values()), modelo.__name__)

    def test_rechaza_huella_incorrecta(self):
        with self.assertRaises(ValidationError):
            aplicar_archivo_actividades([self.prueba.pk], self.admin, "0" * 64)
        self.prueba.refresh_from_db()
        self.assertIsNone(self.prueba.archivada_prueba_en)

    def test_cambio_de_contenido_exige_nueva_revision(self):
        _, huella = preparar_archivo_actividades([self.prueba.pk], self.admin)
        ActividadTecnico.objects.filter(pk=self.prueba.pk).update(labor_realizada="Contenido corregido")
        with self.assertRaises(ValidationError):
            aplicar_archivo_actividades([self.prueba.pk], self.admin, huella)

    def test_ids_faltantes_cancelan_archivo_completo(self):
        with self.assertRaises(ValidationError):
            aplicar_archivo_actividades([self.prueba.pk, 999999999], self.admin, "")
        self.prueba.refresh_from_db()
        self.assertIsNone(self.prueba.archivada_prueba_en)

    def test_ids_vacios_o_no_positivos_rechazados(self):
        for ids in [[], [0], [-1]]:
            with self.assertRaises(ValidationError):
                preparar_archivo_actividades(ids, self.admin)

    def test_coordinador_no_puede_archivar_por_comando(self):
        with self.assertRaises(PermissionDenied):
            preparar_archivo_actividades([self.prueba.pk], self.coordinador)

    def test_administrador_inactivo_no_puede_archivar(self):
        self.admin.is_active = False
        with self.assertRaises(PermissionDenied):
            preparar_archivo_actividades([self.prueba.pk], self.admin)

    def test_administrador_externo_no_puede_archivar(self):
        UsuarioCliente.objects.create(user=self.admin, cliente=self.cliente)
        with self.assertRaises(PermissionDenied):
            preparar_archivo_actividades([self.prueba.pk], self.admin)

    def test_segundo_archivo_no_cambia_fecha_ni_usuario(self):
        self.archivar(); self.prueba.refresh_from_db()
        fecha = self.prueba.archivada_prueba_en
        self.assertEqual(self.archivar(), 0)
        self.prueba.refresh_from_db()
        self.assertEqual(self.prueba.archivada_prueba_en, fecha)

    def test_listado_por_defecto_oculta_archivadas_y_conserva_reales(self):
        self.archivar(); self.client.force_login(self.coordinador)
        respuesta = self.client.get(reverse("lista_actividades"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(list(respuesta.context["actividades"]), [self.real])
        self.assertEqual(respuesta.context["filtro_registro"], "activas")

    def test_filtro_archivadas_permite_consultar_pruebas(self):
        self.archivar(); self.client.force_login(self.coordinador)
        respuesta = self.client.get(reverse("lista_actividades"), {"registro": "archivadas"})
        self.assertEqual(list(respuesta.context["actividades"]), [self.prueba])
        self.assertContains(respuesta, "Prueba archivada el")
        self.assertContains(respuesta, self.admin.username)

    def test_filtros_existentes_siguen_funcionando_en_archivo(self):
        self.archivar(); self.client.force_login(self.coordinador)
        respuesta = self.client.get(reverse("lista_actividades"), {
            "registro": "archivadas", "fecha": "2026-12-04",
        })
        self.assertFalse(respuesta.context["actividades"].exists())

    def test_filtro_desconocido_vuelve_a_activas(self):
        self.archivar(); self.client.force_login(self.coordinador)
        respuesta = self.client.get(reverse("lista_actividades"), {"registro": "todos"})
        self.assertEqual(list(respuesta.context["actividades"]), [self.real])

    def test_usuario_externo_no_consulta_archivo(self):
        UsuarioCliente.objects.create(user=self.coordinador, cliente=self.cliente)
        self.client.force_login(self.coordinador)
        respuesta = self.client.get(reverse("lista_actividades"), {"registro": "archivadas"})
        self.assertEqual(respuesta.status_code, 403)

    def test_comando_preview_y_aplicacion_explicita(self):
        salida = StringIO()
        call_command("archivar_actividades_prueba", ids=[self.prueba.pk],
            usuario=self.admin.username, stdout=salida)
        self.assertIn("Vista previa", salida.getvalue())
        self.prueba.refresh_from_db()
        self.assertIsNone(self.prueba.archivada_prueba_en)
        _, huella = preparar_archivo_actividades([self.prueba.pk], self.admin)
        call_command("archivar_actividades_prueba", ids=[self.prueba.pk],
            usuario=self.admin.username, aplicar=True, confirmar=huella, stdout=StringIO())
        self.prueba.refresh_from_db()
        self.assertIsNotNone(self.prueba.archivada_prueba_en)

    def test_comando_aplicar_sin_huella_no_modifica(self):
        with self.assertRaises(CommandError):
            call_command("archivar_actividades_prueba", ids=[self.prueba.pk],
                usuario=self.admin.username, aplicar=True, stdout=StringIO())
        self.prueba.refresh_from_db()
        self.assertIsNone(self.prueba.archivada_prueba_en)
