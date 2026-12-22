from datetime import date,timedelta
from decimal import Decimal
from io import BytesIO
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError,PermissionDenied
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from . import test_horas_tecnicos as fixtures
from .models import RevisionHorasTecnico,ControlPagoHoras,EventoPagoHoras
from .control_pagos_horas import registrar_accion


class TableroHorasTests(TestCase):
    setUp=fixtures.RevisionTests.setUp
    datos=fixtures.RevisionTests.datos

    def revision(self,**cambios):
        d=self.datos(salario_mensual='2100000',soporte_salario='Referencia local')
        d.update(cambios)
        self.assertEqual(self.client.post(self.url,d).status_code,302)
        return RevisionHorasTecnico.objects.order_by('-version').first()

    def autorizar(self):
        self.usuario.user_permissions.add(Permission.objects.get(codename='gestionar_pagos_horas'))
        for attr in ('_perm_cache','_user_perm_cache','_group_perm_cache'):
            if hasattr(self.usuario,attr):delattr(self.usuario,attr)

    def tablero(self,**filtros):
        return self.client.get(reverse('gestion_humana:tablero_horas'),filtros or {'desde':'2026-12-01','hasta':'2026-12-31'})

    def aprobar(self,r):
        return registrar_accion(self.usuario,self.a.pk,r.pk,'APROBAR')

    def test_matriz_y_grafica_no_duplican_versiones(self):
        self.revision();self.revision(version=1,hora_salida='18:30')
        respuesta=self.tablero()
        self.assertEqual(respuesta.status_code,200)
        self.assertEqual(respuesta.context['kpis']['informes'],1)
        self.assertEqual(respuesta.context['kpis']['calculado'],Decimal('25000.00'))
        self.assertEqual(len(respuesta.context['pagina']),1)
        self.assertEqual(respuesta.context['mensual'][0]['valor'],Decimal('25000.00'))

    def test_filtros_fecha_verificada_y_modalidad(self):
        self.revision(fecha_entrada='2026-12-18',fecha_salida='2026-12-18')
        self.assertEqual(self.tablero(desde='2026-12-21').context['kpis']['informes'],0)
        self.assertEqual(self.tablero(modalidad='LLAMADO').context['kpis']['informes'],0)
        self.assertEqual(self.tablero(tecnico=self.tecnico.pk).context['kpis']['informes'],1)

    def test_fecha_invalida_no_exporta_ni_muestra_totales_enganosos(self):
        self.revision()
        self.assertEqual(self.tablero(desde='2026-12-31',hasta='2026-12-01').context['kpis']['informes'],0)
        self.assertEqual(self.client.get(reverse('gestion_humana:exportar_horas'),{'desde':'invalida'}).status_code,400)

    def test_pendiente_sueldo_no_se_presenta_como_pagado(self):
        self.revision(salario_mensual='',soporte_salario='')
        k=self.tablero().context['kpis']
        self.assertEqual(k['sin_importe'],1);self.assertEqual(k['pagado'],0)
        self.assertEqual(ControlPagoHoras.objects.count(),0)

    def test_aprobar_no_equivale_a_pagar(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        k=self.tablero().context['kpis']
        self.assertEqual(k['aprobado'],Decimal('12500'))
        self.assertEqual(k['pagado'],0);self.assertEqual(k['pendiente'],0)
        self.assertEqual(self.tablero(estado='APROBADO').context['kpis']['informes'],1)

    def test_pago_registra_fecha_referencia_actor_y_no_se_duplica(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        c=registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,12,22),referencia='Transferencia prueba')
        self.assertEqual(c.pagado_por,self.usuario)
        with self.assertRaises(ValidationError):registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,12,22),referencia='Repetida')
        k=self.tablero().context['kpis']
        self.assertEqual(k['pagado'],Decimal('12500'));self.assertEqual(k['aprobado'],0)
        self.assertEqual(EventoPagoHoras.objects.count(),2)

    def test_falta_aprobacion_fecha_o_referencia_impide_pago(self):
        r=self.revision();self.autorizar()
        with self.assertRaises(ValidationError):registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,12,22),referencia='Prueba')
        self.aprobar(r)
        for fecha,ref in [(None,'Prueba'),(timezone.localdate()+timedelta(days=1),'Prueba'),(timezone.localdate(),'')]:
            with self.assertRaises(ValidationError):registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=fecha,referencia=ref)
        self.assertEqual(ControlPagoHoras.objects.get().estado,'APROBADO')

    def test_aprobado_bloquea_edicion_hasta_anular(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        respuesta=self.client.post(self.url,self.datos(version=1,hora_salida='18:00'))
        self.assertContains(respuesta,'importe aprobado o pagado')
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
        with self.assertRaises(ValidationError):registrar_accion(self.usuario,self.a.pk,r.pk,'ANULAR')
        registrar_accion(self.usuario,self.a.pk,r.pk,'ANULAR',motivo='Corregir hora verificada')
        self.revision(version=1,hora_salida='18:30')
        self.assertEqual(RevisionHorasTecnico.objects.count(),2)
        self.assertEqual(EventoPagoHoras.objects.count(),2)

    def test_pago_no_se_anula_y_no_admite_nueva_revision(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Prueba')
        with self.assertRaises(ValidationError):registrar_accion(self.usuario,self.a.pk,r.pk,'ANULAR',motivo='No permitido')
        self.assertContains(self.client.post(self.url,self.datos(version=1)),'importe aprobado o pagado')
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)

    def test_no_se_aprueba_version_obsoleta_ni_sin_importe(self):
        anterior=self.revision();self.revision(version=1);self.autorizar()
        with self.assertRaises(ValidationError):self.aprobar(anterior)
        nuevo=self.revision(version=2,salario_mensual='',soporte_salario='')
        with self.assertRaises(ValidationError):self.aprobar(nuevo)

    def test_permiso_revisar_no_concede_gestionar_pago(self):
        r=self.revision()
        with self.assertRaises(PermissionDenied):self.aprobar(r)
        self.assertEqual(self.tablero().status_code,200)
        self.assertEqual(self.client.get(reverse('gestion_humana:gestionar_pago_horas',args=[r.pk])).status_code,200)
        respuesta=self.client.post(reverse('gestion_humana:gestionar_pago_horas',args=[r.pk]),{'revision':r.pk,'accion':'APROBAR','confirmar':'on'})
        self.assertEqual(respuesta.status_code,403)

    def test_sin_permiso_verificar_no_consulta_tablero_o_excel(self):
        self.usuario.user_permissions.clear()
        self.assertEqual(self.tablero().status_code,403)
        self.assertEqual(self.client.get(reverse('gestion_humana:exportar_horas')).status_code,403)

    def test_descarga_usa_mismos_filtros_y_una_version_con_celdas_numericas(self):
        self.revision();self.revision(version=1,hora_salida='18:30')
        respuesta=self.client.get(reverse('gestion_humana:exportar_horas'),{'desde':'2026-12-01','hasta':'2026-12-31'})
        self.assertEqual(respuesta.status_code,200)
        libro=load_workbook(BytesIO(respuesta.content),data_only=False)
        self.assertEqual(libro['Detalle'].max_row,2)
        self.assertEqual(libro['Detalle']['P2'].value,25000)
        self.assertEqual(libro['Detalle']['P2'].data_type,'n')
        self.assertEqual(libro['Por tecnico']['C2'].value,25000)
        self.assertEqual(libro['Resumen']['B8'].value,25000)
        self.assertEqual(len(libro['Resumen']._charts),1)
        vacio=self.client.get(reverse('gestion_humana:exportar_horas'),{'modalidad':'LLAMADO'})
        self.assertEqual(load_workbook(BytesIO(vacio.content))['Detalle'].max_row,1)

    def test_textos_excel_no_son_formulas(self):
        self.revision()
        self.tecnico.nombre='=1+2';self.tecnico.save()
        respuesta=self.client.get(reverse('gestion_humana:exportar_horas'),{'desde':'2026-12-01','hasta':'2026-12-31'})
        libro=load_workbook(BytesIO(respuesta.content),data_only=False)
        self.assertEqual(libro['Detalle']['G2'].value,'=1+2')
        self.assertEqual(libro['Detalle']['G2'].data_type,'s')

    def test_archivado_no_borra_total_de_pago_ya_registrado(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Prueba')
        type(self.a).objects.filter(pk=self.a.pk).update(archivada_prueba_en=timezone.now())
        self.assertEqual(self.tablero().context['kpis']['pagado'],Decimal('12500'))

    def test_acciones_por_post_con_confirmacion_y_eventos(self):
        r=self.revision();self.autorizar();url=reverse('gestion_humana:gestionar_pago_horas',args=[r.pk])
        self.assertEqual(self.client.get(url).status_code,200)
        self.client.post(url,{'revision':r.pk,'accion':'APROBAR'})
        self.assertEqual(ControlPagoHoras.objects.count(),0)
        self.assertEqual(self.client.post(url,{'revision':r.pk,'accion':'APROBAR','confirmar':'on'}).status_code,302)
        self.assertContains(self.client.get(url),'Aprobado')
        self.assertEqual(self.client.post(url,{'revision':r.pk,'accion':'PAGAR','fecha_pago':timezone.localdate().isoformat(),'referencia':'Prueba local','confirmar':'on'}).status_code,302)
        self.assertContains(self.client.get(url),'Prueba local')

    def test_fecha_de_pago_distingue_mes_de_atencion(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,11,30),referencia='Referencia fecha simulada')
        respuesta=self.tablero()
        self.assertEqual(respuesta.context['mensual'][0]['mes'],'2026-12')
        self.assertEqual(respuesta.context['pagos'][0]['mes'],'2026-11')


    def test_periodo_pago_incluye_atenciones_de_otro_mes(self):
        r=self.revision(fecha_entrada='2026-11-13',fecha_salida='2026-11-13')
        self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=date(2026,12,22),referencia='Pago local de atención anterior')
        self.assertEqual(self.tablero().context['kpis']['informes'],0)
        respuesta=self.tablero(base_fecha='PAGO',desde='2026-12-01',hasta='2026-12-31')
        self.assertEqual(respuesta.context['kpis']['pagado'],Decimal('12500'))
        xlsx=self.client.get(reverse('gestion_humana:exportar_horas'),{'base_fecha':'PAGO','desde':'2026-12-01','hasta':'2026-12-31'})
        libro=load_workbook(BytesIO(xlsx.content))
        self.assertEqual(libro['Detalle'].max_row,2)
        self.assertEqual(libro['Resumen']['A2'].value,'Periodo por fecha de pago')
