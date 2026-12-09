import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook
from gestion_humana.models import Empleado
from operacion.models import Tecnico, UsuarioCliente, Cliente, Accesorio
from inventario.models import (BienInventariable,ActaBien,MovimientoBien,
    ProductoInventario,ExistenciaInventario,MovimientoInventario)
from inventario.bienes_forms import BienForm
from inventario.bienes_servicios import guardar_bien,mover_bienes
from inventario.bienes_permisos import puede_gestionar_bienes,puede_ver_bienes
from inventario.bienes_reportes import datos_valorizacion,crear_excel_valorizacion


class BienesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.admin=User.objects.create_superuser('admin_bienes','admin@example.com','prueba')
        cls.gh=User.objects.create_user('gh_bienes');cls.gh.groups.add(Group.objects.get_or_create(name='GESTION_HUMANA')[0])
        cls.inventario=User.objects.create_user('inv_bienes');cls.inventario.groups.add(Group.objects.get_or_create(name='GESTION_INVENTARIO')[0])
        cls.gerencia=User.objects.create_user('ger_bienes');cls.gerencia.groups.add(Group.objects.get_or_create(name='GESTION_GERENCIA')[0])
        cls.sin_permiso=User.objects.create_user('sin_permiso_bienes')
        cls.tecnico=Tecnico.objects.create(nombre='Andy prueba',valor_hora_diurna=1,valor_hora_nocturna=1)
        comunes=dict(cargo='Trabajador',fecha_ingreso=date(2024,1,1),creado_por=cls.admin,actualizado_por=cls.admin)
        cls.andy=Empleado.objects.create(numero_documento='B001',nombres='Andy',apellidos='Prueba',tipo_empleado='TECNICO',tecnico=cls.tecnico,**comunes)
        cls.oficina=Empleado.objects.create(numero_documento='B002',nombres='Administrativa',apellidos='Prueba',tipo_empleado='ADMINISTRATIVO',**comunes)
        cls.unidad=Cliente.objects.create(nombre='Unidad permisos bienes')

    def setUp(self):
        import tempfile
        from gestion_humana.storage import AlmacenamientoPrivado
        temporal=tempfile.TemporaryDirectory(prefix="prueba_bienes_")
        campo=BienInventariable._meta.get_field("factura");original=campo.storage
        campo.storage=AlmacenamientoPrivado(location=temporal.name)
        self.addCleanup(lambda:setattr(campo,"storage",original))
        self.addCleanup(temporal.cleanup)

    def datos(self,**cambios):
        datos=dict(categoria='HERRAMIENTA',nombre='Llave de tubo',marca='Marca',modelo='Modelo',serial='',
            fecha_adquisicion=date(2026,1,10),valor_adquisicion=Decimal('100000.00'),referencia_factura='F-100',ubicacion='Bodega',observaciones='')
        datos.update(cambios);return datos

    def crear(self,**cambios):
        acta=guardar_bien(self.admin,self.datos(**cambios),uuid.uuid4())
        return acta.movimientos.get().bien

    def entregar(self,bienes,empleado=None,usuario=None,solicitud=None):
        return mover_bienes(usuario or self.admin,'ENTREGA',[b.pk for b in bienes],solicitud or uuid.uuid4(),empleado_id=(empleado or self.andy).pk)

    def devolver(self,bienes,empleado=None,confirmado=True):
        return mover_bienes(self.admin,'DEVOLUCION',[b.pk for b in bienes],uuid.uuid4(),empleado_id=(empleado or self.andy).pk,ubicacion='Oficina principal',confirmado=confirmado)

    def test_alta_crea_codigo_valor_y_auditoria(self):
        bien=self.crear()
        self.assertRegex(bien.codigo,r'^BIEN-\d{6}$')
        self.assertEqual(bien.estado,'DISPONIBLE');self.assertIsNone(bien.responsable_id)
        self.assertEqual(bien.historial.get().acta.tipo,'ALTA')
        self.assertEqual(bien.historial.get().nuevo['valor_adquisicion'],'100000.00')

    def test_valor_desconocido_no_se_convierte_en_cero(self):
        bien=self.crear(valor_adquisicion=None)
        datos=datos_valorizacion();self.assertIsNone(bien.valor_adquisicion)
        self.assertEqual(datos['pendientes'],1);self.assertEqual(datos['total'],0)

    def test_valor_negativo_no_se_guarda(self):
        with self.assertRaises(ValidationError):self.crear(valor_adquisicion=Decimal('-1'))
        self.assertFalse(BienInventariable.objects.exists());self.assertFalse(ActaBien.objects.exists())

    def test_serial_repetido_ignora_mayusculas_y_espacios(self):
        self.crear(serial='ABC123')
        with self.assertRaises(ValidationError):self.crear(serial=' abc123 ')
        self.assertEqual(BienInventariable.objects.count(),1)

    def test_serial_vacio_admite_herramientas_identicas(self):
        self.crear();self.crear();self.assertEqual(BienInventariable.objects.count(),2)

    def test_entrega_multiple_a_tecnico_conserva_valores(self):
        uno,dos=self.crear(),self.crear(nombre='Pinza')
        acta=self.entregar([uno,dos]);uno.refresh_from_db();dos.refresh_from_db()
        self.assertEqual(acta.movimientos.count(),2)
        self.assertEqual(uno.responsable_id,self.andy.pk);self.assertEqual(dos.estado,'ASIGNADO')
        self.assertEqual(datos_valorizacion()['total'],Decimal('200000'))

    def test_entrega_portatil_a_administrativo(self):
        portatil=self.crear(categoria='OFICINA',nombre='Portátil',serial='PORT-1',valor_adquisicion=Decimal('2500000'))
        self.entregar([portatil],empleado=self.oficina);portatil.refresh_from_db()
        self.assertEqual(portatil.responsable_id,self.oficina.pk)
        self.assertEqual(datos_valorizacion()['totales']['OFICINA'],Decimal('2500000'))

    def test_no_entrega_a_empleado_retirado(self):
        bien=self.crear();Empleado.objects.filter(pk=self.andy.pk).update(estado='RETIRADO')
        with self.assertRaises(ValidationError):self.entregar([bien])
        bien.refresh_from_db();self.assertEqual(bien.estado,'DISPONIBLE')

    def test_bien_asignado_no_se_entrega_dos_veces(self):
        bien=self.crear();self.entregar([bien])
        with self.assertRaises(ValidationError):self.entregar([bien],empleado=self.oficina)
        bien.refresh_from_db();self.assertEqual(bien.responsable_id,self.andy.pk)

    def test_lote_invalido_se_revierte_completo(self):
        uno,dos=self.crear(),self.crear(nombre='Pinza');self.entregar([dos])
        with self.assertRaises(ValidationError):self.entregar([uno,dos],empleado=self.oficina)
        uno.refresh_from_db();self.assertEqual(uno.estado,'DISPONIBLE')
        self.assertEqual(ActaBien.objects.filter(tipo='ENTREGA').count(),1)

    def test_devolucion_requiere_recepcion_fisica(self):
        bien=self.crear();self.entregar([bien])
        with self.assertRaises(ValidationError):self.devolver([bien],confirmado=False)
        bien.refresh_from_db();self.assertEqual(bien.estado,'ASIGNADO')

    def test_devolucion_de_otro_trabajador_rechazada(self):
        bien=self.crear();self.entregar([bien])
        with self.assertRaises(ValidationError):self.devolver([bien],empleado=self.oficina)

    def test_devolucion_libera_bien_y_conserva_historial(self):
        bien=self.crear();self.entregar([bien]);acta=self.devolver([bien]);bien.refresh_from_db()
        self.assertIsNone(bien.responsable_id);self.assertEqual(bien.estado,'DISPONIBLE')
        self.assertEqual(bien.ubicacion,'Oficina principal');self.assertEqual(bien.historial.count(),3)
        self.assertEqual(acta.movimientos.get().anterior['responsable_id'],self.andy.pk)

    def test_puede_recibir_devolucion_despues_del_retiro(self):
        bien=self.crear();self.entregar([bien]);Empleado.objects.filter(pk=self.andy.pk).update(estado='RETIRADO')
        self.devolver([bien]);bien.refresh_from_db();self.assertEqual(bien.estado,'DISPONIBLE')

    def test_reparacion_no_disminuye_valorizacion(self):
        bien=self.crear();mover_bienes(self.admin,'ESTADO',[bien.pk],uuid.uuid4(),estado='REPARACION',ubicacion='Taller',observaciones='Revisar herramienta')
        self.assertEqual(datos_valorizacion()['total'],Decimal('100000'))
        with self.assertRaises(ValidationError):self.entregar([bien])

    def test_baja_excluye_valor_sin_borrar_registro(self):
        bien=self.crear();mover_bienes(self.admin,'ESTADO',[bien.pk],uuid.uuid4(),estado='BAJA',ubicacion='Archivo de bajas',observaciones='Daño irreparable')
        self.assertEqual(datos_valorizacion()['total'],0);self.assertTrue(BienInventariable.objects.filter(pk=bien.pk).exists())
        with self.assertRaises(ValidationError):self.entregar([bien])

    def test_no_da_de_baja_bien_en_poder_del_empleado(self):
        bien=self.crear();self.entregar([bien])
        with self.assertRaises(ValidationError):mover_bienes(self.admin,'ESTADO',[bien.pk],uuid.uuid4(),estado='BAJA',ubicacion='Bajas',observaciones='Solicitud')

    def test_motivo_obligatorio_al_cambiar_estado(self):
        bien=self.crear()
        with self.assertRaises(ValidationError):mover_bienes(self.admin,'ESTADO',[bien.pk],uuid.uuid4(),estado='REPARACION')

    def test_reenvio_misma_entrega_es_idempotente(self):
        bien=self.crear();solicitud=uuid.uuid4();uno=self.entregar([bien],solicitud=solicitud);dos=self.entregar([bien],solicitud=solicitud)
        self.assertEqual(uno.pk,dos.pk);self.assertEqual(bien.historial.count(),2)

    def test_misma_solicitud_con_otro_destino_no_se_reutiliza(self):
        bien=self.crear();solicitud=uuid.uuid4();self.entregar([bien],solicitud=solicitud)
        with self.assertRaises(ValidationError):self.entregar([bien],solicitud=solicitud,empleado=self.oficina)

    def test_actualizacion_conserva_datos_de_actas_anteriores(self):
        bien=self.crear();acta=self.entregar([bien]);datos=self.datos(nombre='Nombre corregido',valor_adquisicion=Decimal('120000'),ubicacion='En poder del responsable')
        guardar_bien(self.admin,datos,uuid.uuid4(),bien.pk,'Corrección con factura')
        movimiento=acta.movimientos.get();self.assertEqual(movimiento.nuevo['nombre'],'Llave de tubo')
        self.assertEqual(movimiento.nuevo['valor_adquisicion'],'100000.00')
        self.assertEqual(datos_valorizacion()['total'],Decimal('120000'))

    def test_herramientas_no_modifican_existencias_ni_consumos_de_accesorios(self):
        from inventario.servicios import fijar_saldo_inicial
        accesorio=Accesorio.objects.create(codigo='ACC-SEPARADO',descripcion='Accesorio separado')
        producto=ProductoInventario.objects.create(accesorio=accesorio)
        fijar_saldo_inicial(producto=producto,cantidad=5,precio_referencia=200,unidad_medida='UNID',usuario=self.admin)
        antes=list(ExistenciaInventario.objects.values());movimientos=list(MovimientoInventario.objects.values())
        bien=self.crear();self.entregar([bien]);self.devolver([bien])
        self.assertEqual(antes,list(ExistenciaInventario.objects.values()))
        self.assertEqual(movimientos,list(MovimientoInventario.objects.values()))
        self.assertEqual(datos_valorizacion()['total'],Decimal('100000'))
        self.assertNotIn('existencias',datos_valorizacion())

    def test_excel_separa_categorias_bajas_y_valores_pendientes(self):
        self.crear();self.crear(categoria='OFICINA',nombre='Portátil',valor_adquisicion=Decimal('2000000'))
        self.crear(nombre='Sin factura',valor_adquisicion=None)
        baja=self.crear(nombre='Bien de baja');mover_bienes(self.admin,'ESTADO',[baja.pk],uuid.uuid4(),estado='BAJA',ubicacion='Bajas',observaciones='Daño')
        libro=load_workbook(BytesIO(crear_excel_valorizacion(datos_valorizacion())))
        self.assertEqual(libro.sheetnames,['Resumen','Equipos y herramientas','Bajas (excluidas)'])
        self.assertEqual(libro['Equipos y herramientas'].max_row,4)
        self.assertEqual(libro['Bajas (excluidas)'].max_row,2)
        self.assertEqual(libro['Resumen']['B6'].value,2100000)
        self.assertEqual(libro['Resumen']['B7'].value,1)

    def test_excel_neutraliza_texto_que_parece_formula(self):
        self.crear(nombre='=HYPERLINK("https://ejemplo.invalid")')
        libro=load_workbook(BytesIO(crear_excel_valorizacion(datos_valorizacion())))
        celda=libro['Equipos y herramientas']['C2'];self.assertEqual(celda.data_type,'s');self.assertTrue(celda.value.startswith("'="))

    def test_gh_e_inventario_pueden_gestionar_gerencia_consulta(self):
        for user in [self.gh,self.inventario]:self.assertTrue(puede_gestionar_bienes(user))
        self.assertTrue(puede_ver_bienes(self.gerencia));self.assertFalse(puede_gestionar_bienes(self.gerencia))
        self.assertFalse(puede_ver_bienes(self.sin_permiso))

    def test_gerencia_con_grupo_editor_sigue_solo_consulta(self):
        self.gerencia.groups.add(self.inventario.groups.get());self.assertFalse(puede_gestionar_bienes(self.gerencia))

    def test_externo_no_recibe_acceso_aunque_sea_admin(self):
        UsuarioCliente.objects.create(user=self.admin,cliente=self.unidad)
        self.assertFalse(puede_ver_bienes(self.admin));self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('bienes:lista')).status_code,403)

    def test_usuario_inactivo_no_tiene_permiso(self):
        self.gh.is_active=False;self.assertFalse(puede_gestionar_bienes(self.gh))

    def test_vistas_lectura_y_excel_renderizan(self):
        bien=self.crear();acta=self.entregar([bien]);self.client.force_login(self.gerencia)
        for nombre,args in [('lista',[]),('detalle_bien',[bien.pk]),('acta_bienes',[acta.pk]),('reporte',[]),('excel',[])]:
            respuesta=self.client.get(reverse('bienes:'+nombre,args=args));self.assertEqual(respuesta.status_code,200,nombre)
        self.assertEqual(self.client.post(reverse('bienes:nuevo'),{}).status_code,403)

    def test_filtros_por_responsable_y_codigo(self):
        bien=self.crear();self.entregar([bien]);self.client.force_login(self.gh)
        respuesta=self.client.get(reverse('bienes:lista'),{'empleado':str(self.andy.pk),'buscar':bien.codigo})
        self.assertEqual(list(respuesta.context['pagina']),[bien])
        respuesta=self.client.get(reverse('bienes:lista'),{'empleado':'invalido'})
        self.assertEqual(respuesta.context['pagina'].paginator.count,0)

    def test_formulario_y_entrega_http_ignoran_estado_manipulado(self):
        self.client.force_login(self.gh);datos=self.datos();datos['fecha_adquisicion']='2026-01-10'
        datos.update(solicitud=str(uuid.uuid4()),estado='ASIGNADO',responsable=str(self.andy.pk))
        respuesta=self.client.post(reverse('bienes:nuevo'),datos);self.assertEqual(respuesta.status_code,302)
        bien=BienInventariable.objects.get();self.assertEqual(bien.estado,'DISPONIBLE')
        respuesta=self.client.post(reverse('bienes:entregar'),{'solicitud':str(uuid.uuid4()),'empleado':str(self.andy.pk),'bienes':[str(bien.pk)]})
        self.assertEqual(respuesta.status_code,302);bien.refresh_from_db();self.assertEqual(bien.responsable_id,self.andy.pk)

    def test_soporte_privado_y_formulario_edicion_no_utilizan_url_publica(self):
        soporte=SimpleUploadedFile('factura.pdf',b'%PDF-1.4\nPrueba',content_type='application/pdf')
        bien=self.crear(factura=soporte)
        with self.assertRaises(ValueError):_ = bien.factura.url
        self.client.force_login(self.gh)
        self.assertEqual(self.client.get(reverse('bienes:editar',args=[bien.pk])).status_code,200)
        respuesta=self.client.get(reverse('bienes:factura',args=[bien.pk]))
        self.assertEqual(respuesta.status_code,200);self.assertIn('attachment',respuesta['Content-Disposition'])
        self.assertEqual(respuesta['X-Content-Type-Options'],'nosniff');self.assertTrue(b''.join(respuesta.streaming_content).startswith(b'%PDF-'))
        self.client.force_login(self.sin_permiso)
        self.assertEqual(self.client.get(reverse('bienes:factura',args=[bien.pk])).status_code,403)

    def test_soporte_falso_o_formato_no_permitido_rechazado(self):
        for nombre,contenido in [('falso.pdf',b'<html>falso'),('script.html',b'<html>'),('falsa.png',b'no es imagen')]:
            form=BienForm({**self.datos(),'fecha_adquisicion':'2026-01-10','solicitud':str(uuid.uuid4())},{'factura':SimpleUploadedFile(nombre,contenido)})
            self.assertFalse(form.is_valid());self.assertIn('factura',form.errors)

    def test_fallo_de_auditoria_revierte_el_alta(self):
        with patch('inventario.bienes_servicios.MovimientoBien.objects.create',side_effect=ValidationError('Falló historial')):
            with self.assertRaises(ValidationError):self.crear()
        self.assertFalse(BienInventariable.objects.exists());self.assertFalse(ActaBien.objects.exists())

    def test_soporte_se_limpia_si_falla_la_auditoria_del_alta(self):
        from pathlib import Path
        soporte=SimpleUploadedFile('factura.pdf',b'%PDF-1.4\nPrueba')
        with patch('inventario.bienes_servicios.MovimientoBien.objects.create',side_effect=ValidationError('Historial fallido')):
            with self.assertRaises(ValidationError):self.crear(factura=soporte)
        almacen=BienInventariable._meta.get_field('factura').storage
        self.assertFalse(list(Path(almacen.location).rglob('*.pdf')))
        self.assertFalse(BienInventariable.objects.exists())
