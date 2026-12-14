from datetime import date, time
from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from operacion.models import Cliente, Tecnico, Emergencia, ActividadTecnico, Accesorio, AccesorioActividad, UsuarioCliente
from inventario.models import ProductoInventario, MovimientoInventario
from .models import Liquidacion, DetalleLiquidacion, RevisionMaterialUtilizado, CatalogoPrecio, Cotizacion
from .modelos_costeo import ConfiguracionCosteo, CosteoServicio, EventoCosteo
from .calculos_costeo import reglas_iniciales, horas_por_tecnico
from .costeo_servicios import crear_costeo, guardar_costeo, agregar_concepto, cambiar_estado, actualizar_origen, origen_vigente
from .forms_costeo import AjustesCosteoForm, LineaCosteoForm, PublicarConfiguracionForm
from .conceptos_liquidacion import guardar_concepto, inicial_concepto


class ReglasTiempoTests(SimpleTestCase):
    def calcular(self, fecha='2026-12-14', entrada='17:00', salida='18:10', reglas=None, tecnico=1):
        i=SimpleNamespace(pk=1,numero_informe='INF-1',tecnico_id=tecnico,fecha=date.fromisoformat(fecha),hora_llegada=time.fromisoformat(entrada),hora_salida=time.fromisoformat(salida))
        return horas_por_tecnico([i],reglas or reglas_iniciales())

    def test_30_minutos_cobra_una_hora(self):
        self.assertEqual(self.calcular(salida='17:30')[0]['cantidad'],1)

    def test_60_minutos_cobra_una_hora(self):
        self.assertEqual(self.calcular(salida='18:00')[0]['cantidad'],1)

    def test_70_minutos_cobra_dos_horas(self):
        self.assertEqual(self.calcular()[0]['cantidad'],2)

    def test_90_minutos_cobra_dos_horas(self):
        self.assertEqual(self.calcular(salida='18:30')[0]['cantidad'],2)

    def test_lunes_corte_1630(self):
        filas=self.calcular(entrada='16:00',salida='17:00')
        self.assertEqual({f['tarifa']:f['cantidad'] for f in filas},{'normal':Decimal('.50'),'extra':Decimal('.50')})

    def test_viernes_corte_1600(self):
        self.assertEqual(self.calcular(fecha='2026-12-18',entrada='16:00',salida='16:30')[0]['tarifa'],'extra')

    def test_sabado_cruce_franja_sin_duplicar_horas(self):
        filas=self.calcular(fecha='2026-12-19',entrada='18:45',salida='19:15')
        self.assertEqual({f['tarifa']:f['cantidad'] for f in filas},{'sabado_dia':Decimal('.50'),'sabado_noche':Decimal('.50')})

    def test_gerencia_puede_elegir_redondeo_por_franja(self):
        r=reglas_iniciales();r['redondeo']='POR_FRANJA'
        self.assertEqual(sum(f['cantidad'] for f in self.calcular(fecha='2026-12-19',entrada='18:45',salida='19:15',reglas=r)),2)

    def test_gerencia_puede_asignar_redondeo_a_ultima_franja(self):
        r=reglas_iniciales();r['redondeo']='ULTIMA'
        self.assertEqual({f['tarifa']:f['cantidad'] for f in self.calcular(fecha='2026-12-19',entrada='18:45',salida='19:15',reglas=r)}, {'sabado_dia':Decimal('.25'),'sabado_noche':Decimal('.75')})

    def test_madrugada_cruza_dia_y_cambia_tarifa(self):
        filas=self.calcular(fecha='2026-12-19',entrada='23:30',salida='00:30')
        self.assertEqual({f['tarifa'] for f in filas},{'sabado_noche','festivo_noche'})
        self.assertEqual(sum(f['cantidad'] for f in filas),1)

    def test_festivo_configurado_sobre_dia_laboral(self):
        r=reglas_iniciales();r['festivos']=['2026-12-14']
        self.assertEqual(self.calcular(entrada='09:00',salida='10:00',reglas=r)[0]['tarifa'],'festivo_dia')

    def test_reglas_2027_modifican_tarifas_horarios_y_bloque(self):
        r=reglas_iniciales();r['tarifas']['extra']='40000';r['horarios']['0']=['07:00','15:00'];r['bloque_minutos']=30
        fila=self.calcular(entrada='15:00',salida='15:30',reglas=r)[0]
        self.assertEqual((fila['tarifa'],fila['cantidad'],fila['valor']),('extra',Decimal('.5'),Decimal(40000)))

    def test_tiempo_cero_es_error_no_inventa_24_horas(self):
        with self.assertRaises(ValueError): self.calcular(salida='17:00')

    def test_varios_informes_mismo_tecnico_redondean_total(self):
        base=dict(pk=1,numero_informe='INF',tecnico_id=1,fecha=date(2026,12,14))
        a=SimpleNamespace(**base,hora_llegada=time(17),hora_salida=time(17,20))
        b=SimpleNamespace(**base,hora_llegada=time(18),hora_salida=time(18,20))
        self.assertEqual(sum(f['cantidad'] for f in horas_por_tecnico([a,b],reglas_iniciales())),1)


class CosteoServicioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.fact=U.objects.create_user('fact_costeo');cls.coord=U.objects.create_user('coord_costeo');cls.ger=U.objects.create_user('ger_costeo');cls.otra=U.objects.create_user('otra_fact_costeo');cls.sin=U.objects.create_user('sin_permiso_costeo')
        for u,g in [(cls.fact,'GESTION_FACTURACION'),(cls.coord,'GESTION_COORDINADOR'),(cls.ger,'GESTION_GERENCIA'),(cls.otra,'GESTION_FACTURACION')]:u.groups.add(Group.objects.get_or_create(name=g)[0])
        cls.cliente=Cliente.objects.create(nombre='Unidad costeo',tipo_contrato='SIN_CONTRATO')
        cls.otrocliente=Cliente.objects.create(nombre='Otra unidad costeo',tipo_contrato='SIN_CONTRATO')
        cls.tecnico=Tecnico.objects.create(nombre='Técnico costeo',telefono='1',especialidad='Bombas',valor_hora_diurna=1,valor_hora_nocturna=1)
        cls.servicio=Emergencia.objects.create(cliente=cls.cliente,tecnico=cls.tecnico,numero_caso='EM-COSTEO')
        cls.informe=ActividadTecnico.objects.create(cliente=cls.cliente,tecnico=cls.tecnico,servicio=cls.servicio,
            fecha=date(2026,12,14),hora_llegada=time(17),hora_salida=time(18,30),diagnostico='Daño tubería',labor_realizada='Cambio de unión',numero_informe='COR-COSTEO',enviado_en=timezone.now())
        cls.conf=ConfiguracionCosteo.objects.create(nombre='2026',vigente_desde=date(2026,1,1),reglas=reglas_iniciales(),creado_por=cls.ger)
        cls.accesorio=Accesorio.objects.create(codigo='COST01',descripcion='Unión costeo')
        cls.producto=ProductoInventario.objects.create(accesorio=cls.accesorio,costo_neto_ultimo=10000)
        cls.catalogo=CatalogoPrecio.objects.create(codigo='COST01',descripcion='Unión costeo',valor=18000)
        cls.consumo=AccesorioActividad.objects.create(actividad=cls.informe,accesorio=cls.accesorio,cantidad=2)
        cls.revision=RevisionMaterialUtilizado.objects.create(consumo=cls.consumo,estado='FACTURAR',descripcion_snapshot='Unión costeo',codigo_snapshot='COST01',cantidad_snapshot=2,catalogo_precio=cls.catalogo,valor_unitario_sugerido=18000)

    def crear(self):return crear_costeo(self.informe.pk,self.fact,self.conf.pk)[0]

    def guardar(self,c,**cambios):
        c.refresh_from_db()
        data=dict(version=c.version,administracion=c.administracion,utilidad=c.utilidad,iva=c.iva,modalidad='COSTOS',alcance_revisado=True,observaciones_alcance='Servicio sin cotización ni contrato')
        data.update(cambios)
        form=AjustesCosteoForm(data,costeo=c);self.assertTrue(form.is_valid(),form.errors)
        forms=[]
        for l in c.lineas.select_related('detalle').order_by('pk'):
            d=dict(linea_id=l.pk,cantidad=l.cantidad,costo_unitario=l.costo_unitario,costo_confirmado=True,cobrable=l.cobrable,observaciones=l.observaciones)
            f=LineaCosteoForm(d,linea=l);self.assertTrue(f.is_valid(),f.errors);forms.append(f)
        return guardar_costeo(c.liquidacion_id,self.fact,data['version'],form,forms)

    def test_prepara_costos_reales_y_no_precio_comercial(self):
        antes=MovimientoInventario.objects.count();c=self.crear();liq=c.liquidacion;liq.refresh_from_db();c.refresh_from_db()
        self.assertEqual(c.costo_total,80000) # 2 uniones a 10000 + 2 h a 30000
        self.assertEqual(liq.valor_sin_iva,128000);self.assertEqual(liq.valor_iva,24320);self.assertEqual(liq.valor_total,152320)
        self.assertEqual(MovimientoInventario.objects.count(),antes)
        self.informe.refresh_from_db();self.assertEqual(self.informe.labor_realizada,'Cambio de unión');self.assertEqual(self.informe.hora_salida,time(18,30))

    def test_repetir_preparacion_abre_existente(self):
        c=self.crear();otra,nueva=crear_costeo(self.informe.pk,self.fact,self.conf.pk)
        self.assertFalse(nueva);self.assertEqual(c.pk,otra.pk);self.assertEqual(CosteoServicio.objects.count(),1)

    def test_otro_informe_mismo_servicio_no_duplica(self):
        c=self.crear()
        i=ActividadTecnico.objects.create(cliente=self.cliente,tecnico=self.tecnico,servicio=self.servicio,fecha=self.informe.fecha,hora_llegada=time(19),hora_salida=time(20),labor_realizada='Otro',enviado_en=timezone.now())
        self.assertEqual(crear_costeo(i.pk,self.fact,self.conf.pk)[0].pk,c.pk)

    def test_falta_clasificacion_no_deja_liquidacion_parcial(self):
        self.revision.delete()
        with self.assertRaises(ValidationError): self.crear()
        self.assertEqual(Liquidacion.objects.count(),0)

    def test_sin_costo_exige_confirmacion_antes_de_enviar(self):
        self.producto.costo_neto_ultimo=0;self.producto.save();c=self.crear()
        c.alcance_revisado=True;c.save()
        with self.assertRaises(ValidationError): cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar')

    def test_fuente_sin_horas_no_inventa_costo(self):
        self.informe.hora_llegada=None;self.informe.save()
        with self.assertRaises(ValueError):self.crear()
        self.assertFalse(Liquidacion.objects.exists())

    def test_gerencia_consulta_pero_no_prepara(self):
        with self.assertRaises(PermissionDenied):crear_costeo(self.informe.pk,self.ger,self.conf.pk)

    def test_vigencia_futura_no_aplica_retroactivamente(self):
        conf=ConfiguracionCosteo.objects.create(nombre='2027',vigente_desde=date(2027,1,1),reglas=reglas_iniciales(),creado_por=self.ger)
        with self.assertRaises(ValidationError):crear_costeo(self.informe.pk,self.fact,conf.pk)

    def test_nueva_vigencia_no_modifica_liquidacion_existente(self):
        c=self.crear();reglas=reglas_iniciales();reglas['tarifas']['extra']='99999'
        ConfiguracionCosteo.objects.create(nombre='2027',vigente_desde=date(2027,1,1),reglas=reglas,creado_por=self.ger)
        c.liquidacion.recalcular_totales();c.refresh_from_db();self.assertEqual(c.costo_total,80000)

    def test_liquidacion_antigua_conserva_calculo_original(self):
        liq=Liquidacion.objects.create(cliente=self.cliente,creado_por=self.fact,descripcion='Anterior')
        DetalleLiquidacion.objects.create(liquidacion=liq,tipo='MANO_OBRA',descripcion='Labor',cantidad=1,valor_unitario=10000)
        liq.refresh_from_db();self.assertEqual(liq.valor_total,11900);self.assertFalse(CosteoServicio.objects.filter(liquidacion=liq).exists())

    def test_material_incluido_contrato_es_costo_pero_no_cobro(self):
        self.revision.estado='INCLUIDO_CONTRATO';self.revision.save();c=self.crear();c.refresh_from_db()
        self.assertEqual(c.costo_total,80000);self.assertEqual(c.costo_cobrable,60000)

    def test_material_no_se_puede_importar_en_otra_liquidacion(self):
        c=self.crear();self.revision.refresh_from_db();self.assertEqual(self.revision.detalle_liquidacion.liquidacion_id,c.liquidacion_id)

    def test_costo_snapshot_no_cambia_si_inventario_sube(self):
        c=self.crear();self.producto.costo_neto_ultimo=20000;self.producto.save();c.liquidacion.recalcular_totales();c.refresh_from_db();self.assertEqual(c.costo_total,80000)

    def test_guardar_audita_y_modifica_porcentajes(self):
        c=self.guardar(self.crear(),administracion=20,utilidad=0);c.liquidacion.refresh_from_db()
        self.assertEqual(c.liquidacion.valor_sin_iva,96000);self.assertEqual(c.eventos.first().accion,'Ajuste del costeo')

    def test_edicion_simultanea_no_sobrescribe(self):
        c=self.crear();version=c.version;self.guardar(c,utilidad=25)
        form=AjustesCosteoForm(dict(version=version,administracion=10,utilidad=90,iva=19,modalidad='COSTOS'),costeo=c);self.assertTrue(form.is_valid())
        with self.assertRaises(ValidationError):guardar_costeo(c.liquidacion_id,self.fact,version,form,[])
        c.refresh_from_db();self.assertEqual(c.utilidad,25)

    def test_otro_facturador_no_edita_liquidacion_ajena(self):
        c=self.crear()
        with self.assertRaises(PermissionDenied):agregar_concepto(c.liquidacion_id,self.otra,c.version,{})

    def test_adicional_tarifa_snapshot_y_auditoria(self):
        c=self.crear();agregar_concepto(c.liquidacion_id,self.fact,c.version,dict(tarifa='moto',tipo='TRANSPORTE',descripcion='Moto técnico',cantidad=2,costo_unitario=1,cobrable=True,observaciones='Dos desplazamientos'))
        c.refresh_from_db();self.assertEqual(c.costo_total,110000);self.assertEqual(c.lineas.last().costo_unitario,15000)

    def test_origen_nuevo_informe_bloquea_y_puede_actualizar(self):
        c=self.guardar(self.crear());ActividadTecnico.objects.create(cliente=self.cliente,tecnico=self.tecnico,servicio=self.servicio,fecha=self.informe.fecha,hora_llegada=time(19),hora_salida=time(19,30),labor_realizada='Prueba final',enviado_en=timezone.now())
        self.assertFalse(origen_vigente(c))
        with self.assertRaises(ValidationError):cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar')
        actualizar_origen(c.liquidacion_id,self.fact,c.version);c.refresh_from_db();self.assertTrue(origen_vigente(c));self.assertFalse(c.alcance_revisado)
        self.assertEqual(c.lineas.filter(origen__tipo='material').count(),1)

    def test_envio_requiere_revision_alcance(self):
        c=self.crear()
        with self.assertRaises(ValidationError):cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar')

    def test_flujo_completo_con_revision_y_factura(self):
        c=self.guardar(self.crear());cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar');c.refresh_from_db()
        liq=c.liquidacion;liq.refresh_from_db();datos=inicial_concepto(liq);datos.update(costeo_version=c.version,motivo='Aclarar concepto',diagnostico='Unión averiada',trabajo='Se sustituyó la unión y se verificó funcionamiento.')
        _,form,ok=guardar_concepto(liq.pk,self.coord,datos);self.assertTrue(ok,form.errors)
        c.refresh_from_db();cambiar_estado(liq.pk,self.coord,c.version,'aprobar');c.refresh_from_db()
        cambiar_estado(liq.pk,self.coord,c.version,'facturacion');c.refresh_from_db()
        cambiar_estado(liq.pk,self.fact,c.version,'facturada',factura='FE-100');liq.refresh_from_db();self.assertEqual(liq.estado,'FACTURADA');self.assertEqual(liq.numero_factura,'FE-100')

    def test_aprobacion_de_pagina_antigua_no_procede(self):
        c=self.guardar(self.crear());cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar');c.refresh_from_db();version=c.version
        liq=c.liquidacion;liq.refresh_from_db();d=inicial_concepto(liq);d.update(costeo_version=c.version,diagnostico='D',trabajo='T',motivo='M');guardar_concepto(liq.pk,self.coord,d)
        with self.assertRaises(ValidationError):cambiar_estado(liq.pk,self.coord,version,'aprobar')

    def test_aprobar_exige_concepto_revisado(self):
        c=self.guardar(self.crear());cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar');c.refresh_from_db()
        with self.assertRaises(ValidationError):cambiar_estado(c.liquidacion_id,self.coord,c.version,'aprobar')

    def test_devolver_habilita_ajuste(self):
        c=self.guardar(self.crear());cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar');c.refresh_from_db()
        cambiar_estado(c.liquidacion_id,self.coord,c.version,'devolver',observacion='Ajustar transporte');c.refresh_from_db();self.guardar(c,utilidad=40)

    def test_cotizacion_global_no_suma_materiales_y_horas_otra_vez(self):
        q=Cotizacion.objects.create(cliente=self.cliente,asunto='Reparación global',descripcion='Todo incluido',elaborado_por=self.fact,estado='APROBADA',numero_cotizacion='COT-COSTEO',valor_sin_iva=100000,porcentaje_iva=19)
        c=self.guardar(self.crear(),modalidad='COTIZACION',cotizacion=q.pk)
        c.liquidacion.refresh_from_db();self.assertEqual(c.liquidacion.valor_total,119000);self.assertEqual(c.costo_total,80000)

    def test_cotizacion_otra_unidad_no_se_acepta(self):
        q=Cotizacion.objects.create(cliente=self.otrocliente,asunto='Otra',descripcion='Otra',elaborado_por=self.fact,estado='APROBADA',numero_cotizacion='COT-OTRA')
        c=self.crear();f=AjustesCosteoForm(dict(version=c.version,administracion=10,utilidad=50,iva=19,modalidad='COTIZACION',cotizacion=q.pk),costeo=c)
        self.assertFalse(f.is_valid())

    def test_consulta_simultanea_gerencia_y_coordinacion(self):
        c=self.crear()
        for u in [self.ger,self.coord,self.fact]:
            self.client.force_login(u)
            for name in ['listado_liquidaciones','detalle_costeo']:
                args=[c.liquidacion_id] if name=='detalle_costeo' else []
                r=self.client.get(reverse('gestion_comercial:'+name,args=args));self.assertEqual(r.status_code,200)

    def test_rutas_antiguas_no_permiten_alterar_costeo(self):
        c=self.crear();self.client.force_login(self.fact)
        # La ruta antigua solo permite auxiliar; incluso un superusuario debe pasar por el nuevo editor.
        u=get_user_model().objects.create_superuser('super_costeo',password='x');self.client.force_login(u)
        for name,args in [('editar_liquidacion',[c.liquidacion_id]),('enviar_revision',[c.liquidacion_id]),('aprobar_liquidacion',[c.liquidacion_id]),('eliminar_detalle',[c.lineas.first().detalle_id])]:
            self.assertEqual(self.client.post(reverse('gestion_comercial:'+name,args=args)).status_code,403)

    def test_anonimo_y_externo_no_ven_costos(self):
        c=self.crear();self.assertEqual(self.client.get(reverse('gestion_comercial:detalle_costeo',args=[c.liquidacion_id])).status_code,302)
        self.client.force_login(self.sin);self.assertEqual(self.client.get(reverse('gestion_comercial:listado_liquidaciones')).status_code,403)
        UsuarioCliente.objects.create(user=self.ger,cliente=self.cliente);self.client.force_login(self.ger)
        self.assertEqual(self.client.get(reverse('gestion_comercial:listado_liquidaciones')).status_code,403)

    def test_solo_gerencia_publica_tarifas(self):
        url=reverse('gestion_comercial:configuracion_costeo')
        self.client.force_login(self.fact);self.assertEqual(self.client.get(url).status_code,403)
        self.client.force_login(self.ger);self.assertEqual(self.client.get(url).status_code,200)

    def test_pantalla_servicios_y_preparacion(self):
        self.client.force_login(self.fact)
        self.assertEqual(self.client.get(reverse('gestion_comercial:servicios_liquidar')).status_code,200)
        self.assertEqual(self.client.get(reverse('gestion_comercial:preparar_costeo',args=[self.informe.pk])).status_code,200)

    def test_edicion_formulario_muestra_errores_sin_perder_cambios(self):
        c=self.crear();self.client.force_login(self.fact)
        r=self.client.post(reverse('gestion_comercial:detalle_costeo',args=[c.liquidacion_id]),dict(version=c.version,administracion='-1'))
        self.assertEqual(r.status_code,400);self.assertContains(r,'-1',status_code=400)

    def test_guardado_http_con_formularios_por_renglon(self):
        c=self.crear();self.client.force_login(self.fact)
        data=dict(version=c.version,administracion=10,utilidad=50,iva=19,modalidad='COSTOS',alcance_revisado='on')
        for l in c.lineas.all():
            pref=f'linea_{l.pk}-'
            data.update({pref+'linea_id':l.pk,pref+'cantidad':str(l.cantidad),pref+'costo_unitario':str(l.costo_unitario),pref+'costo_confirmado':'on',pref+'cobrable':'on'})
        r=self.client.post(reverse('gestion_comercial:detalle_costeo',args=[c.liquidacion_id]),data)
        self.assertEqual(r.status_code,302);c.refresh_from_db();self.assertEqual(c.version,2);self.assertTrue(c.alcance_revisado)

    def test_publicar_vigencia_http_y_no_sustituir_fecha_existente(self):
        self.client.force_login(self.ger)
        data=dict(nombre='2027',vigente_desde='2027-01-01',administracion='12',utilidad='40',iva='19',bloque_minutos='60',redondeo='PROPORCIONAL',inicio_dia='06:00',inicio_noche='19:00',corte_aux_semana='19:00',corte_aux_sabado='18:00',confirmar='on',festivos='2027-01-01')
        for n in range(5):data.update({f'dia_{n}':'on',f'entrada_{n}':'07:00',f'salida_{n}':'16:00'})
        for k,v in reglas_iniciales()['tarifas'].items():data['tarifa_'+k]=v
        url=reverse('gestion_comercial:configuracion_costeo')
        self.assertEqual(self.client.post(url,data).status_code,302)
        conf=ConfiguracionCosteo.objects.get(vigente_desde=date(2027,1,1));self.assertEqual(conf.reglas['administracion'],'12')
        self.assertEqual(self.client.post(url,data).status_code,200);self.assertEqual(ConfiguracionCosteo.objects.count(),2)

    def test_modificacion_de_tiempo_sin_motivo_rechazada(self):
        c=self.crear();lineas=list(c.lineas.select_related('detalle').order_by('pk'))
        f=AjustesCosteoForm(dict(version=c.version,administracion=10,utilidad=50,iva=19,modalidad='COSTOS'),costeo=c);self.assertTrue(f.is_valid())
        fs=[]
        for l in lineas:
            datos=dict(linea_id=l.pk,cantidad=3 if l.origen['tipo']=='tiempo' else l.cantidad,costo_unitario=l.costo_unitario,cobrable=l.cobrable,costo_confirmado=True)
            lf=LineaCosteoForm(datos,linea=l);self.assertTrue(lf.is_valid());fs.append(lf)
        with self.assertRaises(ValidationError):guardar_costeo(c.liquidacion_id,self.fact,c.version,f,fs)
        c.refresh_from_db();self.assertEqual(c.version,1);self.assertEqual(c.costo_total,80000)

    def test_duplicacion_de_consumo_con_liquidacion_anterior_se_rechaza(self):
        liq=Liquidacion.objects.create(cliente=self.cliente,creado_por=self.fact,descripcion='Anterior')
        d=DetalleLiquidacion.objects.create(liquidacion=liq,tipo='MATERIAL',descripcion='Anterior',cantidad=2,valor_unitario=18000)
        self.revision.detalle_liquidacion=d;self.revision.save()
        with self.assertRaises(ValidationError):self.crear()
        self.assertFalse(CosteoServicio.objects.exists())

    def test_conflicto_en_concepto_despues_de_otro_guardado(self):
        c=self.guardar(self.crear());cambiar_estado(c.liquidacion_id,self.fact,c.version,'enviar');c.refresh_from_db()
        liq=c.liquidacion;liq.refresh_from_db();datos=inicial_concepto(liq);datos.update(costeo_version=c.version-1,diagnostico='D',trabajo='T',motivo='M')
        _,form,ok=guardar_concepto(liq.pk,self.coord,datos);self.assertFalse(ok);self.assertTrue(form.non_field_errors())

    def test_catalogo_comercial_no_es_obligatorio_para_incluido(self):
        self.revision.estado='GARANTIA';self.revision.catalogo_precio=None;self.revision.valor_unitario_sugerido=None;self.revision.save()
        c=self.crear();self.assertEqual(c.lineas.filter(cobrable=False).count(),1)

    def test_concepto_manual_no_incluye_materiales_falsificados(self):
        c=self.crear()
        with self.assertRaises(ValidationError):agregar_concepto(c.liquidacion_id,self.fact,c.version,dict(tarifa='',tipo='MATERIAL',costo_unitario=1))
        c.refresh_from_db();self.assertEqual(c.version,1)

    def test_cambio_configuracion_no_se_publica_con_horario_invertido(self):
        d=dict(nombre='Nueva',vigente_desde='2027-01-01',administracion=10,utilidad=50,iva=19,bloque_minutos=60,redondeo='PROPORCIONAL',inicio_dia='19:00',inicio_noche='06:00',corte_aux_semana='19:00',corte_aux_sabado='18:00',confirmar=True)
        for k,v in reglas_iniciales()['tarifas'].items():d['tarifa_'+k]=v
        f=PublicarConfiguracionForm(d);self.assertFalse(f.is_valid());self.assertIn('inicio_noche',f.errors)

    def test_gerencia_no_sobrescribe_costeo_ni_aprueba(self):
        c=self.crear();self.client.force_login(self.ger)
        self.assertEqual(self.client.post(reverse('gestion_comercial:detalle_costeo',args=[c.liquidacion_id]),{'version':c.version}).status_code,403)
        with self.assertRaises(PermissionDenied):cambiar_estado(c.liquidacion_id,self.ger,c.version,'aprobar')
