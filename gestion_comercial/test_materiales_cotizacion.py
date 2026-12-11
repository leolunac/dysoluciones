from decimal import Decimal
from urllib.parse import urlparse, parse_qs
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from operacion.models import Cliente, Tecnico, ActividadTecnico, Accesorio, AccesorioActividad
from inventario.models import MovimientoInventario
from .models import (Cotizacion, RevisionMaterialUtilizado, CambioClasificacionMaterial,
    CatalogoPrecio, Liquidacion, DetalleLiquidacion)
from .views import _materiales_disponibles_liquidacion


class MaterialesCotizacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.usuario = U.objects.create_user('fact_cotizacion_material')
        cls.usuario.groups.add(Group.objects.get_or_create(name='GESTION_FACTURACION')[0])
        cls.aux = U.objects.create_user('aux_cotizacion_material')
        cls.aux.groups.add(Group.objects.get_or_create(name='GESTION_AUXILIAR')[0])
        cls.cliente = Cliente.objects.create(nombre='Unidad cotización material', tipo_contrato='SIN_CONTRATO')
        cls.otro = Cliente.objects.create(nombre='Otra unidad cotización', tipo_contrato='SIN_CONTRATO')
        cls.tecnico = Tecnico.objects.create(nombre='Técnico cotización', valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.actividad = ActividadTecnico.objects.create(cliente=cls.cliente, tecnico=cls.tecnico,
            labor_realizada='Reparación', enviado_en=timezone.now())
        cls.accesorio = Accesorio.objects.create(codigo='COT-MAT-1', descripcion='Codo cotización')
        cls.consumo = AccesorioActividad.objects.create(actividad=cls.actividad, accesorio=cls.accesorio, cantidad=2)
        cls.catalogo = CatalogoPrecio.objects.create(codigo='COT-MAT-1', descripcion='Codo comercial cotización', valor=100)
        cls.cotizacion = Cotizacion.objects.create(cliente=cls.cliente, asunto='Reparación completa',
            estado='APROBADA', elaborado_por=cls.aux, numero_cotizacion='COT-PRUEBA-MAT')
        cls.liquidacion = Liquidacion.objects.create(cliente=cls.cliente, creado_por=cls.aux, descripcion='Prueba cotización')

    def setUp(self):
        self.client.force_login(self.usuario)

    def clasificar(self, **cambios):
        datos = {'estado':'INCLUIDO_COTIZACION', 'cotizacion':str(self.cotizacion.pk), 'observaciones':'Ya incluido en propuesta'}
        datos.update(cambios)
        return self.client.post(reverse('gestion_comercial:clasificar_material_utilizado', args=[self.consumo.pk]), datos)

    def test_incluido_conserva_referencia_y_no_afecta_inventario(self):
        movimientos = MovimientoInventario.objects.count()
        r = self.clasificar()
        self.assertEqual(r.status_code, 302)
        revision = RevisionMaterialUtilizado.objects.get(consumo=self.consumo)
        self.assertEqual(revision.estado, 'INCLUIDO_COTIZACION')
        self.assertEqual(revision.cotizacion_incluida, self.cotizacion)
        self.assertEqual(revision.cotizacion_numero_snapshot, 'COT-PRUEBA-MAT')
        self.assertEqual(revision.cantidad_snapshot, Decimal('2'))
        self.assertEqual(MovimientoInventario.objects.count(), movimientos)
        self.assertEqual(CambioClasificacionMaterial.objects.get().registrado_por, self.usuario)
        self.assertFalse(_materiales_disponibles_liquidacion(self.liquidacion).exists())

    def test_no_permite_cotizacion_de_otra_unidad(self):
        Cotizacion.objects.filter(pk=self.cotizacion.pk).update(cliente=self.otro)
        self.clasificar()
        self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_no_permite_cotizacion_sin_aprobar_o_de_prueba(self):
        for estado in ['BORRADOR', 'ENVIADA', 'RECHAZADA', 'ANULADA']:
            Cotizacion.objects.filter(pk=self.cotizacion.pk).update(estado=estado)
            self.clasificar()
            self.assertFalse(RevisionMaterialUtilizado.objects.exists())
        Cotizacion.objects.filter(pk=self.cotizacion.pk).update(estado='APROBADA', es_prueba=True)
        self.clasificar()
        self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_no_permite_referencia_vacia_o_invalida(self):
        for valor in ['', 'invalida', '99999999']:
            self.clasificar(cotizacion=valor)
            self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_reclasificar_limpia_referencia_y_audita_anterior(self):
        self.clasificar()
        self.clasificar(estado='FACTURAR')
        revision = RevisionMaterialUtilizado.objects.get(consumo=self.consumo)
        self.assertIsNone(revision.cotizacion_incluida_id)
        self.assertEqual(revision.cotizacion_numero_snapshot, '')
        self.assertEqual(revision.estado, 'FACTURAR')
        self.assertEqual(CambioClasificacionMaterial.objects.first().anterior['cotizacion_id'], self.cotizacion.pk)
        self.assertTrue(_materiales_disponibles_liquidacion(self.liquidacion).exists())

    def test_consumo_liquidado_no_se_puede_marcar_como_incluido(self):
        self.clasificar(estado='FACTURAR')
        detalle = DetalleLiquidacion.objects.create(liquidacion=self.liquidacion, tipo='MATERIAL', descripcion='Codo', cantidad=2, valor_unitario=100)
        RevisionMaterialUtilizado.objects.filter(consumo=self.consumo).update(detalle_liquidacion=detalle)
        self.clasificar()
        self.assertEqual(RevisionMaterialUtilizado.objects.get(consumo=self.consumo).estado, 'FACTURAR')

    def test_no_incorpora_material_incluido_por_post_manipulado(self):
        self.clasificar()
        revision = RevisionMaterialUtilizado.objects.get(consumo=self.consumo)
        self.client.force_login(self.aux)
        self.client.post(reverse('gestion_comercial:agregar_materiales_liquidacion', args=[self.liquidacion.pk]), {'materiales':[revision.pk]})
        self.assertFalse(self.liquidacion.detalles.exists())
        revision.refresh_from_db(); self.assertIsNone(revision.detalle_liquidacion_id)

    def test_conserva_filtros_sin_redireccion_a_sitios_externos(self):
        r = self.clasificar(volver_estado='FACTURAR', volver_buscar='Unidad & A', volver_fecha_desde='2026-12-01', volver_fecha_hasta='2026-12-31', volver_pagina='2', next='https://externo.example/')
        url = urlparse(r['Location']); datos = parse_qs(url.query)
        self.assertEqual(url.netloc, '')
        self.assertEqual(datos['estado'], ['FACTURAR'])
        self.assertEqual(datos['buscar'], ['Unidad & A'])
        self.assertEqual(datos['pagina'], ['2'])

    def test_clasificacion_invalida_conserva_filtros(self):
        r = self.clasificar(estado='INVALIDO', volver_estado='FACTURAR')
        self.assertIn('estado=FACTURAR', r['Location'])
        self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_lista_muestra_solo_cotizaciones_aprobadas_de_la_unidad(self):
        Cotizacion.objects.create(cliente=self.otro, asunto='Ajena', estado='APROBADA', elaborado_por=self.aux, numero_cotizacion='COT-AJENA')
        self.clasificar()
        r = self.client.get(reverse('gestion_comercial:lista_materiales_utilizados'), {'estado':'INCLUIDO_COTIZACION'})
        self.assertContains(r, 'COT-PRUEBA-MAT')
        self.assertContains(r, 'No cobrar este material por separado')
        self.assertNotContains(r, 'COT-AJENA')

    def test_fallo_del_historial_revierte_clasificacion(self):
        with patch.object(CambioClasificacionMaterial.objects, 'create', side_effect=RuntimeError('Fallo')):
            with self.assertRaises(RuntimeError): self.clasificar()
        self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_solo_facturacion_puede_clasificar(self):
        self.client.force_login(self.aux)
        self.assertEqual(self.clasificar().status_code, 403)

    def test_incluido_en_cotizacion_no_requiere_precio_separado(self):
        self.catalogo.activo = False; self.catalogo.save(update_fields=['activo'])
        self.clasificar()
        revision = RevisionMaterialUtilizado.objects.get(consumo=self.consumo)
        self.assertEqual(revision.estado, 'INCLUIDO_COTIZACION')
        self.assertIsNone(revision.valor_unitario_sugerido)
        self.assertFalse(_materiales_disponibles_liquidacion(self.liquidacion).exists())


    def test_aprobacion_interna_real_habilita_cotizacion(self):
        from django.test import RequestFactory
        from .views import aprobar_cotizacion, finalizar_elaboracion_cotizacion
        from .models import DetalleCotizacion
        U = get_user_model()
        coord = U.objects.create_user('coord_aprobacion_cotizacion')
        coord.groups.add(Group.objects.get_or_create(name='GESTION_COORDINADOR')[0])
        Cotizacion.objects.filter(pk=self.cotizacion.pk).update(estado='BORRADOR')
        DetalleCotizacion.objects.create(cotizacion=self.cotizacion, tipo='SERVICIO', descripcion='Reparación incluida', cantidad=1, valor_unitario=100)
        request = RequestFactory().post('/aprobar-cotizacion/')
        request.user = coord
        self.assertEqual(finalizar_elaboracion_cotizacion(request, self.cotizacion.pk).status_code, 302)
        self.cotizacion.refresh_from_db()
        self.assertEqual(self.cotizacion.estado, 'ELABORADA')
        self.assertEqual(aprobar_cotizacion(request, self.cotizacion.pk).status_code, 302)
        self.cotizacion.refresh_from_db()
        self.assertEqual(self.cotizacion.estado, 'LISTA_ENVIAR')
        self.assertEqual(self.cotizacion.aprobado_por, coord)
        self.clasificar()
        self.assertEqual(RevisionMaterialUtilizado.objects.get(consumo=self.consumo).cotizacion_incluida_id, self.cotizacion.pk)

    def test_lista_enviar_o_enviada_sin_aprobacion_no_habilita(self):
        for estado in ['LISTA_ENVIAR', 'ENVIADA']:
            Cotizacion.objects.filter(pk=self.cotizacion.pk).update(estado=estado, aprobado_por=None, fecha_aprobacion=None)
            self.clasificar()
            self.assertFalse(RevisionMaterialUtilizado.objects.exists())

    def test_enviada_con_aprobacion_interna_se_muestra(self):
        Cotizacion.objects.filter(pk=self.cotizacion.pk).update(estado='ENVIADA', aprobado_por=self.usuario, fecha_aprobacion=timezone.now())
        r = self.client.get(reverse('gestion_comercial:lista_materiales_utilizados'))
        self.assertContains(r, 'COT-PRUEBA-MAT')
        self.clasificar()
        self.assertEqual(RevisionMaterialUtilizado.objects.get(consumo=self.consumo).estado, 'INCLUIDO_COTIZACION')
