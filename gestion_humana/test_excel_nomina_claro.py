from copy import deepcopy
from datetime import date
from decimal import Decimal
from io import BytesIO
from django.test import SimpleTestCase
from openpyxl import load_workbook
from .exportar_consolidado import crear_libro


class ExcelNominaClaroTests(SimpleTestCase):
    def datos(self):
        d=dict(mes='2026-12',desde=date(2026,11,28),hasta=date(2026,12,27),pendientes=0,sin_importe=0,
            grupos=[dict(id=4,nombre='Trabajador prueba',documento='001234',unidades=4,incompleto_emergencias=False,incompleto_transporte=False)],filas=[])
        for tipo,valor in [('Horario extendido','12699.58'),('Horario extendido','12699.58'),('Emergencia','36000'),('Emergencia','24000'),('Transporte','10000')]:
            d['filas'].append(dict(id=4,fecha=date(2026,12,5),tecnico='Andy prueba',unidad='Unidad prueba',informe='COR-PRUEBA',concepto=tipo,horario='16:00 - 17:00',horas=Decimal(1)/24 if tipo=='Horario extendido' else None,valor=Decimal(valor)))
        return d

    def test_total_visible_y_conceptos_reconciliados_con_detalle(self):
        data=crear_libro(self.datos());w=load_workbook(BytesIO(data),data_only=True)
        self.assertEqual(w.sheetnames,['Para Nomina','Detalle de visitas'])
        s=w['Para Nomina']
        self.assertEqual(s['F9'].value,25399.16);self.assertEqual(s['G9'].value,60000);self.assertEqual(s['H9'].value,10000)
        self.assertEqual(s['I9'].value,95399.16);self.assertEqual(s['I5'].value,95399.16)
        self.assertEqual(s['C9'].value,'001234')
        self.assertEqual(s['D9'].value,4)
        self.assertAlmostEqual(s['E9'].value.total_seconds()/3600,2)
        formulas=load_workbook(BytesIO(data),data_only=False)
        self.assertEqual(formulas['Para Nomina']['I9'].data_type,'f')
        self.assertIn('SUMIFS',formulas['Para Nomina']['F9'].value)
        self.assertEqual(w['Detalle de visitas'].max_row,13)

    def test_dos_tecnicos_con_mismo_nombre_no_mezclan_importes(self):
        d=self.datos();g=deepcopy(d['grupos'][0]);g.update(id=5,documento='005678');d['grupos'].append(g)
        f=deepcopy(d['filas'][0]);f.update(id=5,valor=Decimal('5000'));d['filas'].append(f)
        w=load_workbook(BytesIO(crear_libro(d)),data_only=True)
        self.assertEqual(w['Para Nomina']['I9'].value,95399.16)
        self.assertEqual(w['Para Nomina']['I10'].value,5000)
        self.assertEqual(w['Para Nomina']['I5'].value,100399.16)

    def test_valor_pendiente_impide_total_pagable_y_cero_es_valido(self):
        d=self.datos();d['grupos'][0]['incompleto_transporte']=True
        w=load_workbook(BytesIO(crear_libro(d)),data_only=True)
        self.assertEqual(w['Para Nomina']['I5'].value,'PENDIENTE')
        d=self.datos();d['filas'][-1]['valor']=Decimal(0)
        w=load_workbook(BytesIO(crear_libro(d)),data_only=True)
        self.assertEqual(w['Para Nomina']['I5'].value,85399.16)

    def test_nombres_y_documentos_no_se_convierten_en_formulas(self):
        d=self.datos();d['grupos'][0].update(nombre='=1+2',documento='=2+3');d['filas'][0]['unidad']='=3+4'
        w=load_workbook(BytesIO(crear_libro(d)))
        for celda in ('B9','C9'):self.assertEqual(w['Para Nomina'][celda].data_type,'s')
        self.assertEqual(w['Detalle de visitas']['D9'].data_type,'s')

    def test_sin_atenciones_total_cero_y_sin_hojas_vacias_auxiliares(self):
        d=self.datos();d.update(grupos=[],filas=[])
        w=load_workbook(BytesIO(crear_libro(d)),data_only=True)
        self.assertEqual(w['Para Nomina']['I5'].value,0)
        self.assertEqual(len(w.sheetnames),2)
