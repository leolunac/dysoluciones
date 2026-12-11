from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase, override_settings
from django.urls import include, path, reverse
from django.http import HttpResponse
from django.utils import timezone
from inventario.models import ExistenciaInventario, MovimientoInventario, ProductoInventario
from inventario.servicios import fijar_saldo_inicial, obtener_bodega_principal
from inventario.integracion_operacion import registrar_entrega_remision, registrar_consumo_actividad
from .models import (Accesorio, AccesorioActividad, ActividadTecnico, Cliente, DetalleRemision,
                     RecepcionDevolucionRemision, RemisionTecnico, Tecnico)
from .devoluciones_remisiones import devoluciones_pendientes_tecnico
from .views import conciliar_remision, panel_tecnico


def pagina_prueba(request, **kwargs):
    return HttpResponse('OK')


urlpatterns = [
    path('remisiones/<int:remision_id>/', conciliar_remision, name='conciliar_remision'),
    path('remisiones/', pagina_prueba, name='lista_remisiones'),
    path('tecnico/', panel_tecnico, name='panel_tecnico'),
    path('mi-foto/', pagina_prueba, name='mi_foto_tecnico'),
    path('login/', pagina_prueba, name='login'),
    path('logout/', pagina_prueba, name='logout'),
    path('bitacora/', pagina_prueba, name='lista_bitacora'),
    path('preventivos/', pagina_prueba, name='historial_preventivos'),
    path('servicio/<int:servicio_id>/', pagina_prueba, name='servicio_tecnico'),
    path('actividad/', pagina_prueba, name='nueva_actividad'),
    path('comprobante/<int:actividad_id>/', pagina_prueba, name='comprobante_actividad'),
    path('iniciar/<int:programacion_id>/', pagina_prueba, name='iniciar_preventivo'),
    path('gh/', include(([path('mis/', pagina_prueba, name='mis_desprendibles')], 'gestion_humana'), namespace='gestion_humana')),
]


class RecepcionDevolucionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.entregador = User.objects.create_user('entregador')
        cls.otro = User.objects.create_user('otro_coordinador')
        grupo = Group.objects.get_or_create(name='GESTION_COORDINADOR')[0]
        cls.entregador.groups.add(grupo)
        cls.otro.groups.add(grupo)
        cls.usuario = User.objects.create_user('tecnico_devoluciones')
        cls.tecnico = Tecnico.objects.create(user=cls.usuario, nombre='Técnico Uno', telefono='1',
            especialidad='Bombas', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.cliente = Cliente.objects.create(nombre='UNIDAD DEVOLUCIONES', direccion='Calle 1',
            telefono_porteria='1', administrador='Admin', email='u@example.com', tipo_contrato='SIN_CONTRATO')
        cls.accesorio = Accesorio.objects.create(codigo='DEV-01', descripcion='VÁLVULA DE PRUEBA')
        cls.producto = ProductoInventario.objects.create(accesorio=cls.accesorio)
        cls.bodega = obtener_bodega_principal()
        fijar_saldo_inicial(producto=cls.producto, cantidad=100, precio_referencia=1, unidad_medida="UNID", usuario=cls.entregador)
        cls.remision = RemisionTecnico.objects.create(numero_remision='REM-DEV-01', tecnico=cls.tecnico,
            cliente=cls.cliente, entregado_por=cls.entregador)
        cls.detalle = DetalleRemision.objects.create(remision=cls.remision, accesorio=cls.accesorio, cantidad_entregada=10)
        registrar_entrega_remision(cls.remision, cls.entregador)
        cls.actividad = ActividadTecnico.objects.create(tecnico=cls.tecnico, cliente=cls.cliente,
            remision=cls.remision, labor_realizada='Trabajo realizado', enviado_en=timezone.now(), registrado_por=cls.usuario)
        uso = AccesorioActividad.objects.create(actividad=cls.actividad, accesorio=cls.accesorio,
            detalle_remision=cls.detalle, cantidad=4)
        cls.detalle.actualizar_utilizado_desde_informes()
        registrar_consumo_actividad(uso, cls.usuario)

    def datos(self, total='6', confirmar=True):
        d = {'detalles-TOTAL_FORMS':'1','detalles-INITIAL_FORMS':'1','detalles-MIN_NUM_FORMS':'0',
             'detalles-MAX_NUM_FORMS':'1000','detalles-0-id':str(self.detalle.pk),
             'detalles-0-cantidad_utilizada':'4','detalles-0-cantidad_devuelta':total,
             'detalles-0-observaciones':'Recibido en almacén'}
        if confirmar:
            d['confirmar_recepcion'] = 'on'
        return d

    def recibir(self, total='6', confirmar=True, usuario=None):
        self.client.force_login(usuario or self.entregador)
        return self.client.post(reverse('conciliar_remision', args=[self.remision.pk]), self.datos(total, confirmar))

    def saldo(self, ubicacion):
        return ExistenciaInventario.objects.get(producto=self.producto, ubicacion=ubicacion).cantidad

    def test_aviso_solo_despues_de_informe_enviado(self):
        self.actividad.enviado_en = None
        self.actividad.save(update_fields=['enviado_en'])
        self.assertFalse(devoluciones_pendientes_tecnico(self.tecnico).exists())
        self.actividad.enviado_en = timezone.now()
        self.actividad.save(update_fields=['enviado_en'])
        pendientes = list(devoluciones_pendientes_tecnico(self.tecnico))
        self.assertEqual(len(pendientes), 1)
        self.assertEqual(pendientes[0].cantidad_pendiente, Decimal('6'))

    def test_panel_muestra_nombre_codigo_cantidad_y_unidad(self):
        self.client.force_login(self.usuario)
        r = self.client.get(reverse('panel_tecnico'))
        self.assertContains(r, 'Tiene devolución pendiente. Favor legalizar.')
        for texto in ['DEV-01', 'VÁLVULA DE PRUEBA', 'UNIDAD DEVOLUCIONES', 'REM-DEV-01']:
            self.assertContains(r, texto)

    def test_no_muestra_materiales_de_otro_tecnico(self):
        t = Tecnico.objects.create(nombre='Otro', telefono='2', especialidad='Bombas', valor_hora_diurna=1, valor_hora_nocturna=1)
        self.assertFalse(devoluciones_pendientes_tecnico(t).exists())

    def test_relacion_mediante_uso_del_informe(self):
        self.actividad.remision = None
        self.actividad.save(update_fields=['remision'])
        self.assertTrue(devoluciones_pendientes_tecnico(self.tecnico).exists())

    def test_recepcion_parcial_y_total_actualiza_stock_y_auditoria(self):
        self.assertEqual(self.recibir('2').status_code, 302)
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_pendiente, Decimal('4'))
        self.assertTrue(devoluciones_pendientes_tecnico(self.tecnico).exists())
        self.assertEqual(self.saldo(self.bodega), Decimal('92'))
        recibo = RecepcionDevolucionRemision.objects.get()
        self.assertEqual(recibo.recibido_por, self.entregador)
        self.assertEqual(recibo.cantidad, Decimal('2'))
        self.assertEqual(self.recibir('6').status_code, 302)
        self.assertEqual(self.saldo(self.bodega), Decimal('96'))
        self.assertEqual(MovimientoInventario.objects.filter(tipo='DEVOLUCION').count(), 2)
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 2)
        self.assertFalse(devoluciones_pendientes_tecnico(self.tecnico).exists())
        self.remision.refresh_from_db()
        self.assertEqual(self.remision.estado, 'CONCILIADA')

    def test_reenvio_no_duplica_stock_ni_recepcion(self):
        self.recibir('6')
        self.assertContains(self.recibir('6'), 'Esta remisión ya fue conciliada')
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 1)
        self.assertEqual(MovimientoInventario.objects.filter(tipo='DEVOLUCION').count(), 1)
        self.assertEqual(self.saldo(self.bodega), Decimal('96'))

    def test_sin_confirmacion_no_actualiza_stock(self):
        r = self.recibir('6', False)
        self.assertContains(r, 'Marque la confirmación')
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, 0)
        self.assertEqual(self.saldo(self.bodega), Decimal('90'))
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 0)

    def test_otro_coordinador_no_puede_aceptar(self):
        self.assertEqual(self.recibir(usuario=self.otro).status_code, 403)
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 0)

    def test_tecnico_no_puede_aceptar_su_propia_devolucion(self):
        self.usuario.groups.add(Group.objects.get(name='GESTION_COORDINADOR'))
        self.remision.entregado_por = self.usuario
        self.remision.save(update_fields=['entregado_por'])
        self.assertEqual(self.recibir(usuario=self.usuario).status_code, 403)

    def test_sin_entregador_no_inventa_confirmacion(self):
        self.remision.entregado_por = None
        self.remision.save(update_fields=['entregado_por'])
        self.assertEqual(self.recibir().status_code, 403)

    def test_no_puede_recibir_mas_del_saldo(self):
        self.assertEqual(self.recibir('7').status_code, 200)
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 0)
        self.assertEqual(self.saldo(self.bodega), Decimal('90'))

    def test_no_puede_disminuir_devolucion_ya_recibida(self):
        self.recibir('2')
        r = self.recibir('1')
        self.assertContains(r, 'No puede reducir')
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, Decimal('2'))
        self.assertEqual(self.saldo(self.bodega), Decimal('92'))

    def test_cantidades_fraccionarias(self):
        self.assertEqual(self.recibir('2.50').status_code, 302)
        self.assertEqual(self.saldo(self.bodega), Decimal('92.50'))

    def test_fallo_stock_revierte_toda_la_recepcion(self):
        ExistenciaInventario.objects.filter(producto=self.producto, ubicacion__tecnico=self.tecnico).update(cantidad=0)
        self.assertEqual(self.recibir().status_code, 200)
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, 0)
        self.assertEqual(self.saldo(self.bodega), Decimal('90'))
        self.assertFalse(RecepcionDevolucionRemision.objects.exists())

    def test_producto_inactivo_admite_material_ya_entregado(self):
        self.producto.activo = False
        self.producto.save(update_fields=['activo'])
        self.assertEqual(self.recibir().status_code, 302)
        self.assertEqual(self.saldo(self.bodega), Decimal('96'))

    def test_compatibilidad_historica_no_reintegra_dos_veces(self):
        self.recibir('2')
        RecepcionDevolucionRemision.objects.all().delete()
        self.assertEqual(self.recibir('2').status_code, 302)
        self.assertEqual(self.saldo(self.bodega), Decimal('92'))
        self.assertFalse(RecepcionDevolucionRemision.objects.exists())

    def test_diferencia_historica_se_detiene_sin_mover_stock(self):
        DetalleRemision.objects.filter(pk=self.detalle.pk).update(cantidad_devuelta=2)
        r = self.recibir('3')
        self.assertContains(r, 'no coinciden con inventario')
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, Decimal('2'))
        self.assertEqual(self.saldo(self.bodega), Decimal('90'))

    def test_formulario_incompleto_no_cierra_remision(self):
        self.client.force_login(self.entregador)
        r = self.client.post(reverse('conciliar_remision', args=[self.remision.pk]),
            {'detalles-TOTAL_FORMS':'0','detalles-INITIAL_FORMS':'0'})
        self.assertContains(r, 'faltan detalles')
        self.remision.refresh_from_db()
        self.assertEqual(self.remision.estado, 'PENDIENTE')

    def test_historial_muestra_receptor_y_nombre_del_accesorio(self):
        self.recibir('2')
        r = self.client.get(reverse('conciliar_remision', args=[self.remision.pk]))
        self.assertContains(r, 'Recepciones confirmadas')
        self.assertContains(r, 'entregador')
        self.assertContains(r, 'VÁLVULA DE PRUEBA')

    def test_nueva_remision_no_admite_devolucion_anticipada(self):
        from .forms import DetalleRemisionForm
        form = DetalleRemisionForm(data={'accesorio':self.accesorio.pk,
            'cantidad_entregada':'2','cantidad_utilizada':'0','cantidad_devuelta':'1',
            'codigo_accesorio':'','descripcion_accesorio':'','observaciones':''})
        self.assertFalse(form.is_valid())
        self.assertIn('cantidad_devuelta', form.errors)

    def test_otro_coordinador_consulta_historial_sin_boton_de_confirmar(self):
        self.client.force_login(self.otro)
        r = self.client.get(reverse('conciliar_remision', args=[self.remision.pk]))
        self.assertContains(r, 'solo quien entregó los accesorios')
        self.assertNotContains(r, 'Confirmar recepción y guardar')

    def test_dos_informes_no_duplican_el_aviso(self):
        ActividadTecnico.objects.create(tecnico=self.tecnico, cliente=self.cliente,
            remision=self.remision, labor_realizada='Segundo informe', enviado_en=timezone.now())
        self.assertEqual(devoluciones_pendientes_tecnico(self.tecnico).count(), 1)

    def test_fallo_auditoria_revierte_stock_y_detalle(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        with patch.object(RecepcionDevolucionRemision, 'full_clean', side_effect=ValidationError('No se pudo registrar la recepción')):
            r = self.recibir('6')
        self.assertContains(r, 'No se pudo registrar la recepción')
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, 0)
        self.assertEqual(self.saldo(self.bodega), Decimal('90'))
        self.assertFalse(MovimientoInventario.objects.filter(tipo='DEVOLUCION').exists())

    def test_panel_remision_antigua_sin_entregador(self):
        self.remision.entregado_por = None
        self.remision.save(update_fields=['entregado_por'])
        self.client.force_login(self.usuario)
        self.assertContains(self.client.get(reverse('panel_tecnico')), 'Sin responsable registrado')

    def test_cerrada_muestra_aviso_sin_formulario_de_recepcion(self):
        self.recibir('6')
        r = self.client.get(reverse('conciliar_remision', args=[self.remision.pk]))
        self.assertContains(r, 'Esta remisión ya fue conciliada')
        self.assertContains(r, 'Recepciones confirmadas')
        self.assertNotContains(r, 'name="confirmar_recepcion"')
        self.assertNotContains(r, 'Confirmar recepción y guardar')
        self.assertNotContains(r, 'name="detalles-0-cantidad_devuelta"')
        self.assertNotContains(r, 'name="detalles-0-observaciones"')

    def test_post_manipulado_no_modifica_remision_cerrada(self):
        self.recibir('6')
        self.detalle.refresh_from_db()
        observacion = self.detalle.observaciones
        actualizado = RemisionTecnico.objects.get(pk=self.remision.pk).actualizado
        datos = self.datos('0')
        datos['detalles-0-observaciones'] = 'Cambio posterior indebido'
        r = self.client.post(reverse('conciliar_remision', args=[self.remision.pk]), datos)
        self.assertContains(r, 'Esta remisión ya fue conciliada')
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, Decimal('6'))
        self.assertEqual(self.detalle.observaciones, observacion)
        self.assertEqual(RemisionTecnico.objects.get(pk=self.remision.pk).actualizado, actualizado)
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 1)
        self.assertEqual(MovimientoInventario.objects.filter(tipo='DEVOLUCION').count(), 1)
        self.assertEqual(self.saldo(self.bodega), Decimal('96'))

    def test_servicio_directo_bloquea_guardado_cerrado(self):
        from .devoluciones_remisiones import procesar_recepcion_remision
        self.recibir('6')
        _, formset, guardado = procesar_recepcion_remision(self.remision.pk, self.entregador, self.datos('5'))
        self.assertFalse(guardado)
        self.assertIn('ya fue conciliada', str(formset.non_form_errors()))
        self.detalle.refresh_from_db()
        self.assertEqual(self.detalle.cantidad_devuelta, Decimal('6'))

    def test_parcial_mantiene_formulario_habilitado(self):
        self.recibir('2')
        r = self.client.get(reverse('conciliar_remision', args=[self.remision.pk]))
        self.assertNotContains(r, 'Esta remisión ya fue conciliada')
        self.assertContains(r, 'Confirmar recepción y guardar')
        self.assertContains(r, 'name="detalles-0-cantidad_devuelta"')
        self.assertEqual(self.recibir('6').status_code, 302)

    def test_sin_saldo_es_consulta_aunque_estado_no_actualizado(self):
        self.recibir('6')
        RemisionTecnico.objects.filter(pk=self.remision.pk).update(estado='PENDIENTE')
        r = self.client.get(reverse('conciliar_remision', args=[self.remision.pk]))
        self.assertContains(r, 'Esta remisión ya fue conciliada')
        self.assertNotContains(r, 'Confirmar recepción y guardar')
        self.assertContains(self.recibir('6'), 'Esta remisión ya fue conciliada')
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 1)

    def test_otro_usuario_no_puede_enviar_post_a_cerrada(self):
        self.recibir('6')
        self.assertEqual(self.recibir(usuario=self.otro).status_code, 403)
        self.assertEqual(RecepcionDevolucionRemision.objects.count(), 1)
