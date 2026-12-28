from copy import deepcopy
from datetime import date,datetime,time
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError,PermissionDenied
from django.test import TestCase,SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from .parametros_liquidacion import ParametrosLiquidacion,INICIALES,guardar_parametros,vigentes
from .calculo_liquidacion import calcular_liquidacion
from .auxilio_transporte import calcular_auxilio_diario
from .models import RevisionHorasTecnico,ContratoLaboral,Empleado,ControlPagoHoras,EventoPagoHoras
from .control_pagos_horas import registrar_accion
from . import test_horas_tecnicos as fixtures


class CalculoSimpleTests(SimpleTestCase):
    def calcular(self,e,s,tipo='CONTINUA',**reglas):
        r=deepcopy(INICIALES);r.update(reglas)
        p=SimpleNamespace(reglas=r,pk=1,creado=timezone.now(),creado_por=SimpleNamespace(get_username=lambda:'gerencia'))
        p.snapshot=lambda:dict(version=1,vigencia='2026-01-01',reglas=r)
        return calcular_liquidacion(datetime.fromisoformat(e),datetime.fromisoformat(s),tipo,p,Decimal('2133530'),'Contrato de prueba')

    def test_franja_19_a_20_es_diurna_y_desde_20_nocturna(self):
        r=self.calcular('2026-12-21T19:00','2026-12-21T21:00')
        p=r['pago_extendido']
        self.assertEqual([t['factor'] for t in p['tramos']],['1.25','1.90'])
        self.assertEqual(p['total'],'32002.95')

    def test_sabado_completo_a_190(self):
        for inicio in ('08:00','17:00','21:00'):
            e='2026-12-26T'+inicio
            s=datetime.fromisoformat(e).replace(hour=int(inicio[:2])+1).isoformat()
            p=self.calcular(e,s)['pago_extendido']
            self.assertEqual(p['total'],'19303.37')

    def test_cierre_jornada_lunes_jueves_y_viernes(self):
        for dia,esperado in [('2026-12-21',30),('2026-12-18',60)]:
            r=self.calcular(dia+'T16:00',dia+'T17:00')
            self.assertEqual(r['minutos']['EXTENDIDO'],esperado)

    def test_minimo_emergencia_y_tarifa_de_entrada_en_cruce_sabado(self):
        r=self.calcular('2026-12-26T17:30','2026-12-26T18:30','LLAMADO')
        self.assertEqual(r['minutos_reales'],60)
        self.assertEqual(r['pago_emergencia']['total'],'24000.00')
        self.assertEqual(r['minutos_emergencia_reconocidos'],120)

    def test_emergencias_todas_tarifas_y_mas_de_minimo(self):
        for dia,hora,total in [('2026-12-21','17:00','20000.00'),('2026-12-26','18:00','28000.00'),('2026-12-27','10:00','28000.00')]:
            e=dia+'T'+hora;s=dia+'T'+str(int(hora[:2])+1).zfill(2)+':00'
            self.assertEqual(self.calcular(e,s,'LLAMADO')['pago_emergencia']['total'],total)
        r=self.calcular('2026-12-21T17:00','2026-12-21T20:30','LLAMADO')
        self.assertEqual(r['pago_emergencia']['total'],'35000.00')

    def test_festivo_autorizado_no_usa_tarifa_semana(self):
        r=self.calcular('2026-12-25T08:00','2026-12-25T08:30','LLAMADO',festivos=['2026-12-25'])
        self.assertEqual(r['pago_emergencia']['total'],'28000.00')

    def test_extendido_domingo_sin_factor_no_se_inventa(self):
        r=self.calcular('2026-12-27T08:00','2026-12-27T09:00')
        self.assertEqual(r['pago_extendido']['estado'],'PENDIENTE_FACTOR')
        self.assertNotIn('total',r['pago_extendido'])

    def test_cruce_medianoche_minimo_no_se_duplica(self):
        r=self.calcular('2026-12-26T23:30','2026-12-27T00:30','LLAMADO')
        self.assertEqual(r['pago_emergencia']['total'],'28000.00')
        self.assertEqual(r['pago_emergencia']['minutos'],120)

    def test_transporte_parejas_y_parametro(self):
        for n,esperado in [(1,0),(2,10000),(3,10000),(4,20000),(5,20000)]:
            self.assertEqual(calcular_auxilio_diario(n,10000)['total'],esperado)
        self.assertEqual(calcular_auxilio_diario(5,12000,3)['total'],12000)
        self.assertIsNone(calcular_auxilio_diario(2,None)['total'])
        self.assertEqual(calcular_auxilio_diario(1,None)['total'],0)


class FlujoSimpleTests(TestCase):
    def setUp(self):
        fixtures.RevisionTests.setUp(self)
        self.gerente=get_user_model().objects.create_superuser(username='gerente',email='gerente@example.invalid',password='prueba')
        self.r=deepcopy(INICIALES)
        self.param=guardar_parametros(self.gerente,date(2026,1,1),self.r,'Vigencia prueba',0)
        self.nueva=reverse('gestion_humana:liquidar_atencion',args=[self.a.pk])

    def datos(self,**cambios):
        respuesta=self.client.get(self.nueva)
        d=dict(fecha_entrada='2026-12-21',hora_entrada='17:00',fecha_salida='2026-12-21',hora_salida='18:00',contexto='LLAMADO',confirmado='on',observacion='Soporte de prueba',token=respuesta.context['token'],accion='calcular')
        d.update(cambios);return d

    def revisar(self,**cambios):
        d=self.datos(**cambios);p=self.client.post(self.nueva,d)
        self.assertEqual(p.status_code,200)
        self.assertFalse(p.context['form'].errors,p.context['form'].errors)
        d.update(token=p.context['token'],accion='guardar')
        respuesta=self.client.post(self.nueva,d)
        self.assertEqual(respuesta.status_code,302)
        return RevisionHorasTecnico.objects.filter(actividad=self.a).first()

    def test_solo_gerencia_configura_con_historial_y_vigencia(self):
        with self.assertRaises(PermissionDenied):guardar_parametros(self.usuario,date(2027,1,1),self.r,'No',self.param.pk)
        self.assertEqual(self.client.get(reverse('gestion_humana:parametros_liquidacion')).status_code,403)
        nueva=guardar_parametros(self.gerente,date(2027,1,1),dict(self.r,hora_semana='11000'),'Nuevo año',self.param.pk)
        self.assertEqual(vigentes(date(2026,12,31)).pk,self.param.pk)
        self.assertEqual(vigentes(date(2027,1,1)).pk,nueva.pk)
        self.assertIsNone(vigentes(date(2025,12,31)))
        with self.assertRaises(ValidationError):nueva.save()
        with self.assertRaises(ValidationError):nueva.delete()
        with self.assertRaises(ValidationError):guardar_parametros(self.gerente,date(2027,1,1),self.r,'Sesión vieja',self.param.pk)

    def test_formulario_gerencia_publica_version_valida(self):
        self.client.force_login(self.gerente)
        url=reverse('gestion_humana:parametros_liquidacion')
        self.assertEqual(self.client.get(url).status_code,200)
        d=dict(self.r,anterior=self.param.pk,vigencia='2027-01-01',festivos='2027-01-01, 2027-12-25',factor_domingo_festivo='',motivo='Nuevo año',confirmar='on')
        respuesta=self.client.post(url,d)
        self.assertEqual(respuesta.status_code,302)
        self.assertEqual(ParametrosLiquidacion.objects.count(),2)
        self.assertEqual(ParametrosLiquidacion.objects.order_by('-pk').first().reglas['festivos'],[])

    def test_configuracion_invalida_no_se_guarda(self):
        for r in [dict(self.r,divisor='0'),dict(self.r,inicio_nocturno='15:00'),dict(self.r,minimo_emergencia=0)]:
            with self.assertRaises(ValidationError):guardar_parametros(self.gerente,date(2027,1,1),r,'Prueba',self.param.pk)
        self.assertEqual(ParametrosLiquidacion.objects.count(),1)

    def test_preview_no_guarda_y_rechaza_totales_y_tarifas_del_cliente(self):
        d=self.datos(total='999999',hora_semana='1',salario_mensual='9999999',tarifa_auxilio='1')
        p=self.client.post(self.nueva,d)
        self.assertEqual(p.context['resultado']['pago_emergencia']['total'],'20000.00')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_guardar_exige_preview_actual_y_no_duplica(self):
        d=self.datos(accion='guardar');p=self.client.post(self.nueva,d)
        self.assertContains(p,'Pulse Calcular')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)
        d['accion']='calcular';p=self.client.post(self.nueva,d);d.update(token=p.context['token'],accion='guardar')
        self.assertEqual(self.client.post(self.nueva,d).status_code,302)
        self.assertEqual(self.client.post(self.nueva,d).status_code,200)
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)

    def test_cambio_parametro_despues_de_preview_no_se_guarda_sin_recalcular(self):
        d=self.datos();p=self.client.post(self.nueva,d);d.update(token=p.context['token'],accion='guardar')
        guardar_parametros(self.gerente,date(2026,1,1),dict(self.r,hora_semana='11000'),'Cambio',self.param.pk)
        respuesta=self.client.post(self.nueva,d)
        self.assertContains(respuesta,'Pulse Calcular')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_rechaza_token_manipulado_y_usuario_sin_permiso(self):
        d=self.datos(token='falso');self.client.post(self.nueva,d)
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)
        otro=get_user_model().objects.create_user(username='sin_permiso');self.client.force_login(otro)
        self.assertEqual(self.client.get(self.nueva).status_code,403)
        self.assertEqual(self.client.post(self.nueva,d).status_code,403)
        self.assertEqual(self.client.get(reverse('gestion_humana:liquidacion_mensual')).status_code,403)

    def test_sin_parametros_fecha_no_inventa_pago(self):
        d=self.datos(fecha_entrada='2025-01-01',fecha_salida='2025-01-01')
        respuesta=self.client.post(self.nueva,d)
        self.assertContains(respuesta,'Gerencia debe configurar')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_salario_automatico_del_contrato_y_no_de_post(self):
        e=Empleado.objects.create(tecnico=self.tecnico,nombres='Prueba',apellidos='Empleado',numero_documento='123456',fecha_ingreso=date(2026,1,1),creado_por=self.usuario,actualizado_por=self.usuario)
        ContratoLaboral.objects.create(empleado=e,tipo='INDEFINIDO',creado_por=self.usuario,fecha_inicio=date(2026,1,1),salario=Decimal('2133530'),activo=True)
        r=self.revisar(contexto='CONTINUA',hora_entrada='19:00',hora_salida='21:00',salario_mensual='1')
        self.assertEqual(r.clasificacion['pago_extendido']['total'],'32002.95')
        self.assertEqual(r.clasificacion['pago_extendido']['salario_mensual'],'2133530.00')

    def test_emergencia_aprobada_exporta_y_no_cambia_por_nueva_vigencia(self):
        r=self.revisar()
        self.client.force_login(self.gerente)
        registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        guardar_parametros(self.gerente,date(2026,1,1),dict(self.r,hora_semana='20000'),'Cambio tarifa',self.param.pk)
        r.refresh_from_db();self.assertEqual(r.clasificacion['pago_emergencia']['total'],'20000.00')
        self.assertEqual(self.client.post(self.nueva,self.datos()).status_code,200)
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
        c=self.client.get(reverse('gestion_humana:consolidado_mensual'),{'mes':'2026-12'}).context
        self.assertEqual(c['total_emergencia_valor'],Decimal('20000'))
        self.assertEqual(c['total_gasolina'],0)
        self.assertEqual(c['subtotal'],Decimal('20000'))
        self.assertEqual(c['emergencias_pendientes'],0)
        antes=EventoPagoHoras.objects.count()
        respuesta=self.client.get(reverse('gestion_humana:excel_consolidado_mensual'),{'mes':'2026-12'})
        w=load_workbook(BytesIO(respuesta.content),data_only=True)
        self.assertEqual(w['Detalle de visitas']['I9'].value,20000)
        self.assertEqual(w['Para Nomina']['G9'].value,20000)
        self.assertEqual(w['Para Nomina']['I5'].value,20000)
        self.assertEqual(EventoPagoHoras.objects.count(),antes)

    def test_resumen_mensual_y_acceso_anterior_usaan_pantalla_simple(self):
        p=self.client.get(reverse('gestion_humana:liquidacion_mensual'),{'mes':'2026-12','tecnico':self.tecnico.pk})
        self.assertContains(p,'Revisar y calcular')
        self.assertEqual(p.context['pendientes'],1)
        self.assertContains(self.client.get(self.url),'Revisar atención')
        r=self.revisar()
        p=self.client.get(reverse('gestion_humana:liquidacion_mensual'),{'mes':'2026-12','tecnico':self.tecnico.pk})
        self.assertEqual(p.context['total'],Decimal('20000'))
        self.assertContains(p,'Por aprobar')
        self.assertEqual(self.client.get(reverse('gestion_humana:consolidado_mensual'),{'mes':'2026-12'}).context['total_emergencia_valor'],0)

    def test_inicio_sin_errores_y_confirmacion_solo_al_guardar(self):
        respuesta=self.client.get(reverse('gestion_humana:liquidacion_mensual'))
        self.assertEqual(respuesta.status_code,200)
        self.assertFalse(respuesta.context['form'].is_bound)
        d=self.datos();d.pop('confirmado')
        p=self.client.post(self.nueva,d)
        self.assertFalse(p.context['form'].errors)
        d.update(token=p.context['token'],accion='guardar')
        p=self.client.post(self.nueva,d)
        self.assertContains(p,'Confirme los horarios')
        self.assertEqual(RevisionHorasTecnico.objects.count(),0)

    def test_extendido_sin_sueldo_queda_pendiente_no_aprobable(self):
        r=self.revisar(contexto='CONTINUA')
        self.assertEqual(r.clasificacion['pago_liquidacion']['estado'],'PENDIENTE_SALARIO')
        with self.assertRaises(ValidationError):registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_emergencias_aprobadas_mismo_dia_generan_auxilio_completo(self):
        r=self.revisar();registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        from operacion.models import ActividadTecnico
        otra=ActividadTecnico.objects.create(tecnico=self.tecnico,cliente=self.cliente,tipo_actividad='CORRECTIVO',fecha=self.a.fecha,hora_llegada=time(19),hora_salida=time(20),modalidad_correctivo='EMERGENCIA',labor_realizada='Otra emergencia',enviado_en=timezone.now(),numero_informe='COR-OTRA')
        self.a=otra;self.nueva=reverse('gestion_humana:liquidar_atencion',args=[otra.pk])
        r=self.revisar(hora_entrada='19:00',hora_salida='20:00');registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        c=self.client.get(reverse('gestion_humana:consolidado_mensual'),{'mes':'2026-12'}).context
        self.assertEqual(c['total_emergencia_valor'],40000)
        self.assertEqual(c['total_auxilios'],1)
        self.assertEqual(c['total_gasolina'],10000)
        self.assertEqual(c['subtotal'],50000)
        self.assertEqual(c['total_unidades'],1)
        self.assertEqual(c['total_emergencias'],2)

    def test_revision_historica_aprobada_conserva_importe_al_activar_parametros(self):
        from .clasificacion_horas import clasificar_horas
        from .pagos_horas import calcular_pago_extendido
        from .views_horas import fuente
        e=datetime(2026,12,21,21);s=datetime(2026,12,21,22)
        clas=clasificar_horas(e,s,'CONTINUA');clas['pago_extendido']=calcular_pago_extendido(60,2133530,'Histórico')
        r=RevisionHorasTecnico.objects.create(actividad=self.a,version=1,entrada_verificada=timezone.make_aware(e),salida_verificada=timezone.make_aware(s),contexto='CONTINUA',motivo='Histórico',verificacion='Histórico',reporte_original=fuente(self.a),clasificacion=clas,revisado_por=self.usuario)
        registrar_accion(self.gerente,self.a.pk,r.pk,'APROBAR')
        r.refresh_from_db()
        self.assertEqual(ControlPagoHoras.objects.get(actividad=self.a).valor,Decimal('12699.58'))
        self.assertNotIn('pago_liquidacion',r.clasificacion)
        self.assertContains(self.client.get(self.nueva),'Sus valores se conservan')
