from datetime import date,time
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied,ValidationError
from django.test import TestCase,SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from operacion.models import ActividadTecnico,Cliente,Tecnico
from .models import RevisionHorasTecnico,ControlPagoHoras,EventoPagoHoras
from .views_horas import marca_fuente
from .control_pagos_horas import registrar_accion
from .auxilio_transporte import TarifaAuxilioTransporte,guardar_tarifa,calcular_auxilio_diario
from .consolidado_mensual import corte_mensual,mes_en_curso
from . import test_horas_tecnicos as fixtures


class CorteAuxilioTests(SimpleTestCase):
    def test_corte_cruza_anio_y_febrero(self):
        self.assertEqual(corte_mensual(date(2027,1,1)),(date(2026,12,28),date(2027,1,27)))
        self.assertEqual(corte_mensual(date(2024,3,1)),(date(2024,2,28),date(2024,3,27)))
        with self.assertRaises(ValueError):corte_mensual(date(1,1,1))

    def test_dia_28_pasa_al_siguiente_periodo(self):
        self.assertEqual(mes_en_curso(date(2026,12,27)),date(2026,12,1))
        self.assertEqual(mes_en_curso(date(2026,12,28)),date(2027,1,1))

    def test_auxilio_solo_por_parejas_completas(self):
        for n,esperado in [(0,0),(1,0),(2,10000),(3,10000),(4,20000),(5,20000),(6,30000)]:
            self.assertEqual(calcular_auxilio_diario(n,10000)['total'],Decimal(esperado))
        self.assertIsNone(calcular_auxilio_diario(2,None)['total'])
        for n in (-1,True,1.5):
            with self.assertRaises(ValueError):calcular_auxilio_diario(n,10000)


class ConsolidadoAuxilioTests(TestCase):
    setUp=fixtures.RevisionTests.setUp

    def configurar(self,valor='10000'):
        admin=get_user_model().objects.filter(username='gerente_auxilio').first()
        if not admin:admin=get_user_model().objects.create_superuser(username='gerente_auxilio',password='prueba',email='test@example.invalid')
        ultima=TarifaAuxilioTransporte.objects.first()
        return guardar_tarifa(admin,Decimal(valor),'Valor autorizado para prueba',ultima.pk if ultima else 0)

    def crear(self,dia=date(2026,12,22),contexto='CONTINUA',aprobar=False,tecnico=None,cliente=None):
        t=tecnico or self.tecnico;c=cliente or self.cliente
        a=ActividadTecnico.objects.create(tecnico=t,cliente=c,tipo_actividad='CORRECTIVO',fecha=dia,
            hora_llegada=time(16,30),hora_salida=time(18),modalidad_correctivo='EMERGENCIA' if contexto=='LLAMADO' else 'EXTENDIDO',
            labor_realizada='Prueba local',enviado_en=timezone.now(),numero_informe=f'COR-REPORTE-{ActividadTecnico.objects.count()+1}')
        tarifa=TarifaAuxilioTransporte.objects.first()
        d={'version':0,'fuente':marca_fuente(a),'tarifa_auxilio':tarifa.pk if tarifa else 0,
            'fecha_entrada':dia.isoformat(),'hora_entrada':'16:30','fecha_salida':dia.isoformat(),'hora_salida':'18:00',
            'contexto':contexto,'salario_mensual':'2100000','soporte_salario':'Referencia de prueba',
            'motivo':'Prueba local','verificacion':'Prueba con portería','confirmado':'on','accion':'guardar'}
        respuesta=self.client.post(reverse('gestion_humana:revisar_horas_tecnico',args=[a.pk]),d)
        self.assertEqual(respuesta.status_code,302)
        r=RevisionHorasTecnico.objects.get(actividad=a)
        if aprobar:
            self.usuario.user_permissions.add(Permission.objects.get(codename='gestionar_pagos_horas'))
            for nombre in ('_perm_cache','_user_perm_cache','_group_perm_cache'):
                if hasattr(self.usuario,nombre):delattr(self.usuario,nombre)
            registrar_accion(self.usuario,a.pk,r.pk,'APROBAR')
        return r

    def reporte(self,mes='2026-12',**extra):
        return self.client.get(reverse('gestion_humana:consolidado_mensual'),{'mes':mes,**extra})

    def test_solo_gerencia_puede_configurar(self):
        self.assertEqual(self.client.get(reverse('gestion_humana:configurar_auxilio')).status_code,403)
        with self.assertRaises(PermissionDenied):guardar_tarifa(self.usuario,Decimal('10000'),'No autorizado',0)
        self.assertEqual(TarifaAuxilioTransporte.objects.count(),0)

    def test_parametros_guardan_version_y_rechazan_edicion_y_cambios_obsoletos(self):
        t=self.configurar();u=t.creado_por
        with self.assertRaises(ValidationError):guardar_tarifa(u,Decimal('20000'),'Sesión anterior',0)
        with self.assertRaises(ValidationError):t.save()
        self.configurar('12000')
        self.assertEqual(TarifaAuxilioTransporte.objects.count(),2)
        t.refresh_from_db();self.assertEqual(t.valor,Decimal('10000'))

    def test_configuracion_ui_exige_confirmacion_y_motivo(self):
        t=self.configurar();self.client.force_login(t.creado_por)
        url=reverse('gestion_humana:configurar_auxilio')
        self.assertEqual(self.client.get(url).status_code,200)
        for cambios in [{'valor':'0','motivo':'Prueba','confirmado':'on'}, {'valor':'20000','motivo':'','confirmado':'on'}, {'valor':'20000','motivo':'Prueba'}]:
            self.assertEqual(self.client.post(url,{'anterior':t.pk,**cambios}).status_code,200)
        self.assertEqual(TarifaAuxilioTransporte.objects.count(),1)
        self.assertEqual(self.client.post(url,{'anterior':t.pk,'valor':'12000','motivo':'Nuevo valor','confirmado':'on'}).status_code,302)

    def test_liquidadora_recibe_parametro_y_snapshot_no_cambia(self):
        t=self.configurar();r=self.crear(contexto='LLAMADO');self.crear(contexto='LLAMADO')
        self.assertEqual(r.clasificacion['parametros_auxilio']['valor'],'10000.00')
        self.configurar('20000')
        r.refresh_from_db();self.assertEqual(r.clasificacion['parametros_auxilio']['version'],t.pk)
        contexto=self.reporte().context
        self.assertEqual(contexto['total_gasolina'],Decimal('10000'))

    def test_no_puede_usar_version_manipulada_del_parametro(self):
        t=self.configurar()
        a=self.a
        d=fixtures.RevisionTests.datos(self,tarifa_auxilio=0)
        respuesta=self.client.post(self.url,d)
        self.assertContains(respuesta,'Gerencia cambió el auxilio')
        self.assertEqual(RevisionHorasTecnico.objects.filter(actividad=a).count(),0)

    def test_consolidado_suma_atenciones_y_unidades_por_tecnico(self):
        c=Cliente.objects.create(nombre='Segunda unidad',direccion='',telefono_porteria='',administrador='',email='',tipo_contrato='SIN_CONTRATO')
        self.crear(aprobar=True);self.crear(dia=date(2026,12,23),cliente=c,aprobar=True)
        c=self.reporte().context
        self.assertEqual(c['total_valor'],Decimal('37500'))
        self.assertEqual(c['total_minutos'],180)
        self.assertEqual(c['total_unidades'],2)
        self.assertEqual(c['grupos'][0]['duracion'],'3:00')
        self.assertEqual(len(c['grupos'][0]['filas']),2)

    def test_periodo_desde_28_hasta_27_y_despues_al_siguiente(self):
        self.crear(dia=date(2026,11,27),aprobar=True)
        self.crear(dia=date(2026,11,28),aprobar=True)
        self.crear(dia=date(2026,12,27),aprobar=True)
        self.crear(dia=date(2026,12,28),aprobar=True)
        self.assertEqual(self.reporte().context['total_atenciones'],2)
        self.assertEqual(self.reporte('2027-01').context['total_atenciones'],1)

    def test_sin_aprobar_y_pagados_no_se_envian_como_pendientes_nomina(self):
        self.crear()
        r=self.crear(aprobar=True)
        registrar_accion(self.usuario,r.actividad_id,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Prueba local')
        c=self.reporte().context
        self.assertEqual(c['total_atenciones'],0)
        self.assertEqual(c['pendientes_aprobacion'],1)
        self.assertEqual(c['pagados_excluidos'],1)

    def test_gasolina_agrupa_por_tecnico_y_dia_y_no_por_horario_extendido(self):
        self.configurar()
        for _ in range(3):self.crear(contexto='LLAMADO')
        self.crear(contexto='LLAMADO',dia=date(2026,12,23))
        otro=Tecnico.objects.create(nombre='Segundo técnico',telefono='',especialidad='',valor_hora_diurna=0,valor_hora_nocturna=0)
        self.crear(contexto='LLAMADO',tecnico=otro)
        self.crear(aprobar=True)
        c=self.reporte().context
        self.assertEqual(c['total_emergencias'],5)
        self.assertEqual(c['total_auxilios'],1)
        self.assertEqual(c['total_gasolina'],Decimal('10000'))
        self.assertEqual(c['total_valor'],Decimal('18750'))

    def test_dia_sin_tarifa_o_con_tarifas_distintas_es_pendiente_no_cero(self):
        self.crear(contexto='LLAMADO');self.crear(contexto='LLAMADO')
        c=self.reporte().context
        self.assertTrue(c['auxilio_pendiente']);self.assertIsNone(c['subtotal'])
        self.configurar();self.crear(contexto='LLAMADO')
        self.assertTrue(self.reporte().context['auxilio_pendiente'])

    def test_una_sola_ultima_revision_por_informe_y_no_incluye_pruebas_archivadas(self):
        self.configurar();r=self.crear(contexto='LLAMADO')
        r.actividad.archivada_prueba_en=timezone.now();r.actividad.save()
        self.assertEqual(self.reporte().context['total_emergencias'],0)
        r=self.crear(aprobar=True)
        self.assertEqual(self.reporte().context['total_atenciones'],1)

    def test_excel_hojas_valores_numericos_y_no_modifica_pagos(self):
        self.configurar();r=self.crear(aprobar=True)
        self.crear(contexto='LLAMADO');self.crear(contexto='LLAMADO')
        antes=EventoPagoHoras.objects.count()
        respuesta=self.client.get(reverse('gestion_humana:excel_consolidado_mensual'),{'mes':'2026-12'})
        self.assertEqual(respuesta.status_code,200)
        w=load_workbook(BytesIO(respuesta.content),data_only=True)
        self.assertEqual(w.sheetnames,['Para Nomina','Detalle de visitas'])
        self.assertEqual(w['Para Nomina']['F9'].value,18750)
        self.assertEqual(w['Para Nomina']['H9'].value,10000)
        # Las emergencias antiguas sin valor no deben convertirse en un total pagable.
        self.assertEqual(w['Para Nomina']['G9'].value,'PENDIENTE')
        self.assertEqual(w['Para Nomina']['I9'].value,'PENDIENTE')
        self.assertEqual(w['Para Nomina']['I5'].value,'PENDIENTE')
        self.assertEqual(EventoPagoHoras.objects.count(),antes)
        self.assertEqual(ControlPagoHoras.objects.get(revision=r).estado,'APROBADO')

    def test_sin_permiso_y_filtros_invalidos_no_descargan(self):
        self.assertEqual(self.reporte(mes='invalido').status_code,200)
        self.assertEqual(self.client.get(reverse('gestion_humana:excel_consolidado_mensual'),{'mes':'invalido'}).status_code,400)
        self.usuario.user_permissions.clear()
        self.assertEqual(self.reporte().status_code,403)
        self.assertEqual(self.client.get(reverse('gestion_humana:excel_consolidado_mensual'),{'mes':'2026-12'}).status_code,403)

    def test_documentos_en_excel_no_se_interpretan_como_formulas(self):
        self.crear(aprobar=True)
        self.tecnico.nombre='=1+2';self.tecnico.save()
        r=self.client.get(reverse('gestion_humana:excel_consolidado_mensual'),{'mes':'2026-12'})
        w=load_workbook(BytesIO(r.content))
        self.assertEqual(w['Para Nomina']['B9'].data_type,'s')
        self.assertEqual(w['Para Nomina']['B9'].value,'=1+2')
