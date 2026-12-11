import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from inventario.models import ProductoInventario, ExistenciaInventario, MovimientoInventario
from inventario.servicios import fijar_saldo_inicial, obtener_bodega_principal
from inventario.integracion_operacion import obtener_ubicacion_tecnico, registrar_consumo_actividad
from .models import (Cliente, Tecnico, TurnoGuardia, Emergencia, Accesorio, RemisionTecnico,
    RetiroAccesoriosGuardia, ActividadTecnico, AccesorioActividad, EventoServicio, UsuarioCliente)
from .retiros_guardia import registrar_retiro, revisar_retiro, turno_retiro, consulta_retiros
from .devoluciones_remisiones import puede_recibir_devolucion, procesar_recepcion_remision


class RetirosGuardiaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.coord = U.objects.create_user('coord_retiros')
        cls.coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        cls.telefono_user = U.objects.create_user('telefono_retiros')
        cls.ejecutor = U.objects.create_user('ejecutor_retiros')
        cls.ajeno = U.objects.create_user('ajeno_retiros')
        cls.telefono = Tecnico.objects.create(user=cls.telefono_user, nombre='Teléfono retiros', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.atencion = Tecnico.objects.create(user=cls.ejecutor, nombre='Ejecutor retiros', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.otro = Tecnico.objects.create(user=cls.ajeno, nombre='Otro retiros', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.cliente = Cliente.objects.create(nombre='Unidad retiro guardia', tipo_contrato='SIN_CONTRATO')
        cls.accesorio = Accesorio.objects.create(codigo='RG-01', descripcion='Codo retiro guardia')
        cls.producto = ProductoInventario.objects.create(accesorio=cls.accesorio)
        cls.bodega = obtener_bodega_principal()
        fijar_saldo_inicial(producto=cls.producto, cantidad=100, precio_referencia=1, unidad_medida='UNID', usuario=cls.coord)

    def setUp(self):
        ahora = timezone.now()
        self.turno = TurnoGuardia.objects.create(telefono=self.telefono, atencion=self.atencion,
            inicio=ahora-timedelta(hours=1), fin=ahora+timedelta(hours=2), creado_por=self.coord)
        self.servicio = Emergencia.objects.create(cliente=self.cliente, tecnico=self.atencion,
            guardia=self.turno, estado='EN_PROCESO', descripcion_falla='Fuga', tipo_servicio='CORRECTIVO')
        self.token = uuid.uuid4()

    def retiro(self, cantidad='5', usuario=None, token=None, **kwargs):
        return registrar_retiro(usuario or self.ejecutor, self.servicio.pk,
            [{'producto': self.producto.pk, 'cantidad': cantidad}], token or self.token,
            confirmado=kwargs.pop('confirmado', True), **kwargs)

    def saldo(self, lugar):
        return ExistenciaInventario.objects.get(producto=self.producto, ubicacion=lugar).cantidad

    def test_ejecutor_registra_directamente_y_mueve_stock(self):
        retiro, creado = self.retiro()
        self.assertTrue(creado)
        self.assertEqual(retiro.estado, 'PENDIENTE')
        self.assertEqual(retiro.retirado_por, self.ejecutor)
        self.assertEqual(retiro.remision.servicio, self.servicio)
        self.assertEqual(retiro.remision.tecnico, self.atencion)
        self.assertIsNone(retiro.remision.entregado_por_id)
        self.assertEqual(self.saldo(self.bodega), Decimal('95'))
        self.assertEqual(self.saldo(obtener_ubicacion_tecnico(self.atencion)), Decimal('5'))
        self.assertEqual(retiro.detalles.get().codigo, 'RG-01')
        self.assertEqual(MovimientoInventario.objects.filter(tipo='TRASLADO').count(), 1)

    def test_telefono_no_tiene_que_confirmar_ni_puede_retirar(self):
        self.assertIsNone(turno_retiro(self.telefono_user))
        with self.assertRaises(PermissionDenied): self.retiro(usuario=self.telefono_user)
        self.assertFalse(RetiroAccesoriosGuardia.objects.exists())

    def test_fuera_de_turno_no_puede_retirar(self):
        with self.assertRaises(PermissionDenied): self.retiro(usuario=self.ajeno)
        TurnoGuardia.objects.filter(pk=self.turno.pk).update(fin=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(PermissionDenied): self.retiro()

    def test_guardia_futura_no_puede_retirar(self):
        TurnoGuardia.objects.filter(pk=self.turno.pk).update(inicio=timezone.now()+timedelta(minutes=1))
        with self.assertRaises(PermissionDenied): self.retiro()

    def test_guardia_finalizada_manualmente_no_puede_retirar(self):
        TurnoGuardia.objects.filter(pk=self.turno.pk).update(activo=False)
        with self.assertRaises(PermissionDenied): self.retiro()

    def test_usuario_inactivo_o_externo_no_puede_retirar(self):
        self.ejecutor.is_active = False
        with self.assertRaises(PermissionDenied): self.retiro()
        self.ejecutor.is_active = True
        UsuarioCliente.objects.create(user=self.ejecutor, cliente=self.cliente)
        with self.assertRaises(PermissionDenied): self.retiro()

    def test_caso_ajeno_o_cerrado_no_admite_retiro(self):
        for cambios in [{'guardia': None}, {'tecnico': self.otro}, {'estado': 'CERRADA'}]:
            Emergencia.objects.filter(pk=self.servicio.pk).update(**cambios)
            with self.assertRaises(ValidationError): self.retiro()
            Emergencia.objects.filter(pk=self.servicio.pk).update(guardia=self.turno, tecnico=self.atencion, estado='EN_PROCESO')

    def test_reenvio_no_duplica_remision_ni_movimientos(self):
        primero, _ = self.retiro()
        segundo, creado = self.retiro(cantidad='5.00')
        self.assertEqual(primero.pk, segundo.pk); self.assertFalse(creado)
        self.assertEqual(RemisionTecnico.objects.count(), 1)
        self.assertEqual(MovimientoInventario.objects.filter(tipo='TRASLADO').count(), 1)
        self.assertEqual(self.saldo(self.bodega), Decimal('95'))

    def test_token_reutilizado_con_otras_cantidades_no_modifica(self):
        self.retiro()
        with self.assertRaises(ValidationError): self.retiro(cantidad='6')
        self.assertEqual(self.saldo(self.bodega), Decimal('95'))

    def test_sin_confirmacion_fisica_no_mueve_stock(self):
        with self.assertRaises(ValidationError): self.retiro(confirmado=False)
        self.assertFalse(RemisionTecnico.objects.exists())
        self.assertEqual(self.saldo(self.bodega), Decimal('100'))

    def test_stock_insuficiente_revierte_remision_y_salida(self):
        with self.assertRaises(ValidationError): self.retiro(cantidad='101')
        self.assertFalse(RemisionTecnico.objects.exists()); self.assertFalse(RetiroAccesoriosGuardia.objects.exists())
        self.assertEqual(self.saldo(self.bodega), Decimal('100'))

    def test_no_permite_productos_inactivos(self):
        self.producto.activo = False; self.producto.save(update_fields=['activo'])
        with self.assertRaises(ValidationError): self.retiro()
        self.assertFalse(RemisionTecnico.objects.exists())

    def test_cantidades_invalidas_y_repetidas_no_se_admiten(self):
        for cantidad in ['0', '-1', 'NaN', '1.001', 'Infinity']:
            with self.subTest(cantidad=cantidad), self.assertRaises(ValidationError): self.retiro(cantidad=cantidad)
        with self.assertRaises(ValidationError):
            registrar_retiro(self.ejecutor, self.servicio.pk, [{'producto':self.producto.pk,'cantidad':1}]*2, uuid.uuid4(), confirmado=True)

    def test_fallo_auditoria_revierte_stock_y_remision(self):
        with patch('operacion.retiros_guardia.registrar_evento', side_effect=RuntimeError('Fallo')):
            with self.assertRaises(RuntimeError): self.retiro()
        self.assertFalse(RetiroAccesoriosGuardia.objects.exists()); self.assertFalse(RemisionTecnico.objects.exists())
        self.assertEqual(self.saldo(self.bodega), Decimal('100'))

    def test_aprobacion_posterior_no_mueve_inventario(self):
        retiro, _ = self.retiro()
        movimientos = MovimientoInventario.objects.count()
        TurnoGuardia.objects.filter(pk=self.turno.pk).update(activo=False)
        revisado, nuevo = revisar_retiro(self.coord, retiro.pk, 'Salida revisada', confirmado=True)
        self.assertTrue(nuevo); self.assertEqual(revisado.estado, 'REVISADO')
        revisado.remision.refresh_from_db()
        self.assertEqual(revisado.remision.entregado_por, self.coord)
        self.assertTrue(puede_recibir_devolucion(self.coord, revisado.remision))
        self.assertEqual(MovimientoInventario.objects.count(), movimientos)
        self.assertEqual(self.saldo(self.bodega), Decimal('95'))
        _, nuevo = revisar_retiro(self.coord, retiro.pk, confirmado=True)
        self.assertFalse(nuevo); self.assertEqual(MovimientoInventario.objects.count(), movimientos)

    def test_ejecutor_no_puede_aprobar_su_propio_retiro(self):
        retiro, _ = self.retiro()
        self.ejecutor.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        with self.assertRaises(PermissionDenied): revisar_retiro(self.ejecutor, retiro.pk, confirmado=True)

    def test_sin_revision_no_se_puede_recibir_devolucion(self):
        retiro, _ = self.retiro()
        self.assertFalse(puede_recibir_devolucion(self.coord, retiro.remision))
        with self.assertRaises(PermissionDenied): procesar_recepcion_remision(retiro.remision_id, self.coord, {})

    def test_solo_coord_consulta_todos_y_tecnico_solo_los_propios(self):
        retiro, _ = self.retiro()
        self.assertEqual(list(consulta_retiros(self.ejecutor)), [retiro])
        self.assertFalse(consulta_retiros(self.ajeno).exists())
        self.assertFalse(consulta_retiros(self.telefono_user).exists())
        self.assertEqual(list(consulta_retiros(self.coord)), [retiro])

    def test_ciclo_consumo_y_devolucion_reintegra_solo_sobrante(self):
        retiro, _ = self.retiro()
        revisar_retiro(self.coord, retiro.pk, confirmado=True)
        actividad = ActividadTecnico.objects.create(tecnico=self.atencion, cliente=self.cliente,
            servicio=self.servicio, remision=retiro.remision, labor_realizada='Cambio', enviado_en=timezone.now())
        detalle = retiro.remision.detalles.get()
        uso = AccesorioActividad.objects.create(actividad=actividad, accesorio=self.accesorio, detalle_remision=detalle, cantidad=2)
        detalle.actualizar_utilizado_desde_informes(); registrar_consumo_actividad(uso, self.ejecutor)
        datos = {'detalles-TOTAL_FORMS':'1','detalles-INITIAL_FORMS':'1','detalles-MIN_NUM_FORMS':'0','detalles-MAX_NUM_FORMS':'1000',
            'detalles-0-id':str(detalle.pk),'detalles-0-cantidad_utilizada':'2','detalles-0-cantidad_devuelta':'3','detalles-0-observaciones':'Recibido', 'confirmar_recepcion':'on'}
        _, _, guardado = procesar_recepcion_remision(retiro.remision_id, self.coord, datos)
        self.assertTrue(guardado)
        self.assertEqual(self.saldo(self.bodega), Decimal('98'))
        self.assertEqual(self.saldo(obtener_ubicacion_tecnico(self.atencion)), Decimal('0'))

    def test_pagina_registro_solo_ejecutor(self):
        self.client.force_login(self.telefono_user)
        self.assertEqual(self.client.get(reverse('nuevo_retiro_guardia')).status_code, 403)
        self.client.force_login(self.ejecutor)
        r = self.client.get(reverse('nuevo_retiro_guardia'))
        self.assertContains(r, 'Registrar retiro y generar remisión')
        self.assertContains(r, self.servicio.numero_caso)

    def test_sin_permiso_no_consulta_retiro_ajeno_por_id(self):
        retiro, _ = self.retiro()
        self.client.force_login(self.ajeno)
        self.assertEqual(self.client.get(reverse('detalle_retiro_guardia', args=[retiro.pk])).status_code, 404)

    def test_aprobacion_http_solo_post_y_no_repite_movimientos(self):
        retiro, _ = self.retiro()
        self.client.force_login(self.coord)
        url = reverse('aprobar_retiro_guardia', args=[retiro.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'confirmar':'on'}).status_code, 302)
        self.assertEqual(self.client.post(url, {'confirmar':'on'}).status_code, 302)
        self.assertEqual(MovimientoInventario.objects.filter(tipo='TRASLADO').count(), 1)

    def test_formulario_post_genera_una_sola_remision(self):
        self.client.force_login(self.ejecutor)
        datos = {'solicitud':str(self.token), 'servicio':str(self.servicio.pk), 'confirmar':'on',
            'accesorios-TOTAL_FORMS':'1', 'accesorios-INITIAL_FORMS':'0',
            'accesorios-MIN_NUM_FORMS':'1', 'accesorios-MAX_NUM_FORMS':'20',
            'accesorios-0-producto':str(self.producto.pk), 'accesorios-0-cantidad':'5'}
        url = reverse('nuevo_retiro_guardia')
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertEqual(RetiroAccesoriosGuardia.objects.count(), 1)
        self.assertEqual(self.saldo(self.bodega), Decimal('95'))

    def test_fallo_segundo_accesorio_revierte_primero(self):
        otro = Accesorio.objects.create(codigo='RG-02', descripcion='Segundo sin stock')
        producto = ProductoInventario.objects.create(accesorio=otro)
        with self.assertRaises(ValidationError):
            registrar_retiro(self.ejecutor, self.servicio.pk,
                [{'producto':self.producto.pk,'cantidad':5},{'producto':producto.pk,'cantidad':1}], self.token, confirmado=True)
        self.assertEqual(self.saldo(self.bodega), Decimal('100'))
        self.assertFalse(RemisionTecnico.objects.exists())
        self.assertEqual(MovimientoInventario.objects.filter(tipo='TRASLADO').count(), 0)

    def test_revisar_sin_confirmacion_no_asigna_responsable(self):
        retiro, _ = self.retiro()
        with self.assertRaises(ValidationError): revisar_retiro(self.coord, retiro.pk)
        retiro.remision.refresh_from_db()
        self.assertIsNone(retiro.remision.entregado_por_id)
