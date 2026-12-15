from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.test import TestCase, RequestFactory, Client
from django.template import Engine, RequestContext
from django.template.loader import get_template
from django.urls import reverse
from inventario.models import ProductoInventario, ExistenciaInventario, MovimientoInventario
from inventario.servicios import fijar_saldo_inicial, obtener_bodega_principal
from inventario.integracion_operacion import registrar_entrega_remision
from .models import Cliente, Tecnico, RemisionTecnico, DetalleRemision, Accesorio, UsuarioCliente
from .archivo_remisiones import archivar_remision_prueba, puede_archivar_remisiones
from .views import lista_remisiones, conciliar_remision


class ArchivarRemisionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.admin = U.objects.create_superuser('admin_archivo', password='prueba')
        cls.gerente = U.objects.create_user('gerente_archivo')
        cls.gerente.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        cls.coord = U.objects.create_user('coord_archivo')
        cls.coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.tecnico = Tecnico.objects.create(nombre='Técnico archivo', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.unidad = Cliente.objects.create(nombre='Unidad archivo', tipo_contrato='SIN_CONTRATO')
        cls.accesorio = Accesorio.objects.create(codigo='ARCH-01', descripcion='Buje archivo')
        cls.producto = ProductoInventario.objects.create(accesorio=cls.accesorio)
        fijar_saldo_inicial(producto=cls.producto, cantidad=20, precio_referencia=1,
            unidad_medida='UNID', usuario=cls.admin)

    def setUp(self):
        self.r = RemisionTecnico.objects.create(numero_remision='PRUEBA-ARCH', tecnico=self.tecnico,
            cliente=self.unidad, entregado_por=self.coord)

    def archivar(self, usuario=None, motivo='Prueba de integración verificada'):
        return archivar_remision_prueba(self.r.pk, usuario or self.admin, motivo, confirmar=True)

    def captura(self):
        return (list(ExistenciaInventario.objects.order_by('pk').values()),
                list(MovimientoInventario.objects.order_by('pk').values()))

    def test_vacia_archivable_sin_modificar_estado_ni_inventario(self):
        antes = self.captura()
        self.archivar(self.gerente)
        self.r.refresh_from_db()
        self.assertIsNotNone(self.r.archivada_prueba_en)
        self.assertEqual(self.r.archivada_prueba_por, self.gerente)
        self.assertEqual(self.r.estado, 'PENDIENTE')
        self.assertEqual(self.captura(), antes)

    def test_conciliada_conserva_detalles_y_movimientos(self):
        d = DetalleRemision.objects.create(remision=self.r, accesorio=self.accesorio,
            cantidad_entregada=2, cantidad_utilizada=1, cantidad_devuelta=1)
        registrar_entrega_remision(self.r, self.admin)
        self.r.estado = 'CONCILIADA'; self.r.save(update_fields=['estado'])
        antes = self.captura(); datos = list(self.r.detalles.values())
        self.archivar()
        self.assertEqual(self.captura(), antes)
        self.assertEqual(list(self.r.detalles.values()), datos)
        self.assertTrue(RemisionTecnico.objects.filter(pk=self.r.pk).exists())

    def test_no_oculta_saldo_pendiente(self):
        DetalleRemision.objects.create(remision=self.r, cantidad_entregada=2, cantidad_utilizada=1)
        with self.assertRaises(ValidationError): self.archivar()
        self.r.refresh_from_db(); self.assertIsNone(self.r.archivada_prueba_en)

    def test_no_confia_en_estado_conciliada_si_existe_saldo(self):
        self.r.estado = 'CONCILIADA'; self.r.save(update_fields=['estado'])
        DetalleRemision.objects.create(remision=self.r, cantidad_entregada=2)
        with self.assertRaises(ValidationError): self.archivar()

    def test_no_permite_cantidades_inconsistentes(self):
        DetalleRemision.objects.create(remision=self.r, cantidad_entregada=1, cantidad_utilizada=2)
        with self.assertRaises(ValidationError): self.archivar()

    def test_coordinador_no_puede_archivar(self):
        with self.assertRaises(PermissionDenied): self.archivar(self.coord)

    def test_inactivo_no_puede_archivar(self):
        self.admin.is_active = False
        self.assertFalse(puede_archivar_remisiones(self.admin))
        with self.assertRaises(PermissionDenied): self.archivar()

    def test_perfil_externo_no_recibe_permiso_aunque_sea_superusuario(self):
        UsuarioCliente.objects.create(user=self.admin, cliente=self.unidad)
        with self.assertRaises(PermissionDenied): self.archivar()

    def test_exige_confirmacion_y_motivo(self):
        for motivo,confirmar in [('corto',True),('Motivo suficiente',False),('x'*1001,True)]:
            with self.assertRaises(ValidationError):
                archivar_remision_prueba(self.r.pk,self.admin,motivo,confirmar)

    def test_repeticion_conserva_auditoria_original(self):
        r = self.archivar(); fecha = r.archivada_prueba_en
        self.archivar(self.gerente, 'Segundo motivo no debe reemplazar')
        self.r.refresh_from_db()
        self.assertEqual(self.r.archivada_prueba_en, fecha)
        self.assertEqual(self.r.archivada_prueba_por, self.admin)
        self.assertEqual(self.r.motivo_archivo_prueba, 'Prueba de integración verificada')

    def lista(self, usuario, query=None, post=None):
        factory = RequestFactory()
        req = factory.post('/remisiones/',post) if post is not None else factory.get('/remisiones/', query or {})
        req.user = usuario
        req._dont_enforce_csrf_checks = True
        with patch('operacion.views.render', return_value=HttpResponse('OK')) as render:
            respuesta = lista_remisiones(req)
        return respuesta, render.call_args.args[2] if render.called else None

    def test_listado_activo_oculta_archivada_y_consulta_gerencia_la_conserva(self):
        self.archivar()
        _, contexto = self.lista(self.gerente)
        self.assertEqual(list(contexto['remisiones']), [])
        _, contexto = self.lista(self.gerente, {'registro':'archivadas'})
        self.assertEqual([r.pk for r in contexto['remisiones']], [self.r.pk])

    def test_coordinacion_no_ve_archivadas_ni_recibe_boton(self):
        self.archivar()
        _, c = self.lista(self.coord, {'registro':'archivadas'})
        self.assertEqual(list(c['remisiones']), [])
        self.assertFalse(c['puede_archivar_pruebas'])

    def test_post_autorizado_archiva_y_redirige(self):
        respuesta,_ = self.lista(self.gerente, post={'accion':'archivar_prueba',
            'remision_id':str(self.r.pk),'motivo':'Registro de prueba confirmado','confirmar_prueba':'on'})
        self.assertEqual(respuesta.status_code,302)
        self.r.refresh_from_db(); self.assertIsNotNone(self.r.archivada_prueba_en)

    def test_post_no_autorizado_no_modifica(self):
        respuesta,_ = self.lista(self.coord, post={'accion':'archivar_prueba','remision_id':str(self.r.pk)})
        self.assertEqual(respuesta.status_code,403)
        self.r.refresh_from_db(); self.assertIsNone(self.r.archivada_prueba_en)

    def test_error_de_saldo_aparece_en_pantalla(self):
        DetalleRemision.objects.create(remision=self.r, cantidad_entregada=1)
        respuesta,c = self.lista(self.admin,post={'accion':'archivar_prueba',
            'remision_id':str(self.r.pk),'motivo':'Registro de prueba confirmado','confirmar_prueba':'on'})
        self.assertEqual(respuesta.status_code,200)
        self.assertIn('saldos pendientes', c['error_archivo'])

    def test_archivada_no_recibe_post_de_conciliacion(self):
        self.archivar()
        req = RequestFactory().post('/remisiones/conciliar/', {})
        req.user = self.coord
        self.assertEqual(conciliar_remision(req,self.r.pk).status_code,403)

    def test_get_no_archiva_y_template_muestra_control_gerencia(self):
        respuesta, contexto = self.lista(self.gerente)
        self.assertEqual(respuesta.status_code, 200)
        fuente = get_template('remisiones/lista.html').template.source
        engine = Engine(loaders=[('django.template.loaders.locmem.Loader', {
            'base.html': '{% block content %}{% endblock %}', 'lista.html': fuente,
        })])
        req = RequestFactory().get('/remisiones/'); req.user = self.gerente
        contenido = engine.get_template('lista.html').render(RequestContext(req, contexto))
        self.assertIn('Archivar como prueba', contenido)
        self.assertIn('csrfmiddlewaretoken', contenido)
        self.r.refresh_from_db(); self.assertIsNone(self.r.archivada_prueba_en)

    def test_csrf_rechaza_post_sin_token(self):
        cliente = Client(enforce_csrf_checks=True);cliente.force_login(self.admin)
        respuesta = cliente.post(reverse('lista_remisiones'), {'accion':'archivar_prueba'})
        self.assertEqual(respuesta.status_code,403)

    def test_retiro_guardia_pendiente_impide_archivo(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import TurnoGuardia, Emergencia, RetiroAccesoriosGuardia
        otro = Tecnico.objects.create(nombre='Otro archivo', valor_hora_diurna=1, valor_hora_nocturna=1)
        ahora = timezone.now()
        turno = TurnoGuardia.objects.create(telefono=self.tecnico, atencion=otro,
            inicio=ahora, fin=ahora+timedelta(hours=1), activo=False, creado_por=self.admin)
        servicio = Emergencia.objects.create(cliente=self.unidad, tecnico=otro,
            descripcion_falla='Prueba', guardia=turno)
        RetiroAccesoriosGuardia.objects.create(guardia=turno, servicio=servicio,
            remision=self.r, retirado_por=self.admin, huella='prueba')
        with self.assertRaises(ValidationError): self.archivar()
