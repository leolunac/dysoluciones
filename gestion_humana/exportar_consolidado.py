from io import BytesIO
from decimal import Decimal
import re
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment


def crear_consolidado(datos):
    libro=Workbook();res=libro.active;res.title='Resumen mensual'
    mes=datos['mes_referencia'].strftime('%Y-%m')
    res.append(['D&S SOLUCIONES EN BOMBEO S.A.S.'])
    res.append(['Consolidado mensual - horario extendido y gasolina'])
    res.append(['Mes de referencia',mes,'Corte desde',datos['desde'],'Hasta',datos['hasta']])
    res.append(['PARCIAL: faltan valores de horas de emergencia' if datos['total_emergencias'] else 'Horario extendido: última revisión aprobada sin pagar.'])
    res.append(['Generado',datos['consultado_en'].replace(tzinfo=None)])
    res.append(['Corte del 28 al 27 por fecha de entrada verificada. Descargar no marca pagado ni incorpora valores a Nómina.'])
    res.append(['Técnico','Empleado','Documento','Atenciones HE','Unidades','Horas HE (h:mm)','Minutos HE','Horas HE decimales','Extendido aprobado COP','Auxilios','Gasolina COP','Subtotal disponible COP','Horas emergencia por liquidar'])
    encabezado=['Fecha atención','Unidad atendida','Informe','Versión','Entrada verificada','Salida verificada','Horas HE (h:mm)','Minutos HE','Horas HE decimales','Valor aprobado COP','Aprobó','Fecha aprobación']
    detalle=libro.create_sheet('Detalle extendido');detalle.append(['Técnico','Empleado','Documento']+encabezado)
    gasolina=libro.create_sheet('Gasolina por dia');gasolina.append(['Técnico','Fecha','Emergencias verificadas','Auxilios','Valor unitario COP','Gasolina calculada COP','Estado','Versiones de parámetros','Unidades e informes'])
    emergencias=libro.create_sheet('Emergencias pendientes');emergencias.append(['Técnico','Fecha','Unidad','Informe','Versión','Entrada verificada','Salida verificada','Minutos reales','Minutos reconocidos','Valor horas de emergencia'])
    for g in datos['grupos']:
        res.append([g['tecnico'].nombre,g['empleado'],g['documento'],g['atenciones'],g['unidades'],g['duracion'],g['minutos'],g['horas_decimales'],g['valor'],g['auxilios'],g['gasolina'],g['subtotal'],g['emergencias']])
        nombre=re.sub(r'[\\/*?:\[\]]',' ',g['tecnico'].nombre)
        hoja=libro.create_sheet((f"T{g['tecnico'].pk} {nombre}")[:31])
        hoja.append([g['empleado']]);hoja.append(['Técnico',g['tecnico'].nombre,'Documento',g['documento']])
        hoja.append(['Mes de referencia',mes,'Desde',datos['desde'],'Hasta',datos['hasta']])
        hoja.append(['Subtotal de HE + gasolina. Las horas de emergencia siguen pendientes de liquidación.' if g['emergencias'] else 'Atenciones aprobadas sin pagar; no es comprobante de pago.'])
        hoja.append(encabezado)
        for f in g['filas']:
            r=f['revision'];c=f['control']
            fila=[f['entrada'].date(),r.actividad.cliente.nombre,r.actividad.numero_informe,r.version,
                  f['entrada'].replace(tzinfo=None),f['salida'].replace(tzinfo=None),f['duracion'],
                  f['minutos']['EXTENDIDO'],f['horas_decimales'],c.valor,f['aprobador_nombre'],
                  c.aprobado_en.astimezone(f['entrada'].tzinfo).replace(tzinfo=None)]
            hoja.append(fila);detalle.append([g['tecnico'].nombre,g['empleado'],g['documento']]+fila)
        hoja.append(['TOTAL HE',None,None,None,None,None,g['duracion'],g['minutos'],g['horas_decimales'],g['valor']])
        hoja.append(['Gasolina por día','Emergencias','Auxilios','Valor unitario COP','Gasolina COP','Estado','Versión parámetros','Unidades e informes'])
        for d in g['gasolina_dias']:
            referencias='; '.join(f"{f['revision'].actividad.cliente.nombre} / {f['revision'].actividad.numero_informe}" for f in d['filas'])
            estado='Calculado, no pagado' if d['total'] is not None else 'Pendiente: parámetros ausentes o distintos'
            gasolina.append([g['tecnico'].nombre,d['fecha'],d['emergencias'],d['auxilios'],d.get('valor_unitario'),d['total'],estado,d['versiones'],referencias])
            hoja.append([d['fecha'],d['emergencias'],d['auxilios'],d.get('valor_unitario'),d['total'],estado,d['versiones'],referencias])
            for f in d['filas']:
                r=f['revision']
                emergencias.append([g['tecnico'].nombre,d['fecha'],r.actividad.cliente.nombre,r.actividad.numero_informe,r.version,
                    f['entrada'].replace(tzinfo=None),f['salida'].replace(tzinfo=None),r.clasificacion['minutos_reales'],
                    r.clasificacion.get('minutos_emergencia_reconocidos'),None])
        hoja.append(['TOTAL GASOLINA',g['gasolina']]);hoja.append(['SUBTOTAL DISPONIBLE HE + GASOLINA',g['subtotal']])
        hoja.freeze_panes='C6';hoja.auto_filter.ref=f'A5:L{5+len(g["filas"])}'
    res.append(['TOTAL PARCIAL HE + GASOLINA' if datos['total_emergencias'] else 'TOTAL HORARIO EXTENDIDO',None,None,datos['total_atenciones'],datos['total_unidades'],datos['total_duracion'],datos['total_minutos'],datos['total_horas'],datos['total_valor'],datos['total_auxilios'],None if datos['auxilio_pendiente'] else datos['total_gasolina'],datos['subtotal'],datos['total_emergencias']])
    res.append(['Excluidos: sin aprobar',datos['pendientes_aprobacion'],'Sin importe HE',datos['sin_importe'],'Ya pagados',datos['pagados_excluidos']])
    res.append(['Una descarga repetida no genera otro pago. Use informe y versión para identificar cada atención.'])
    res.append(['El auxilio usa la tarifa de Gerencia guardada al verificar cada emergencia. Falta de parámetro no significa cero.'])
    res.freeze_panes='D8';res.auto_filter.ref=f'A7:M{7+len(datos["grupos"])}'
    for hoja in (detalle,gasolina,emergencias):hoja.freeze_panes='C2';hoja.auto_filter.ref=hoja.dimensions
    for hoja in libro:
        hoja.sheet_view.showGridLines=False
        cabecera=7 if hoja==res else 1 if hoja in (detalle,gasolina,emergencias) else 5
        for fila in hoja:
            for c in fila:
                if isinstance(c.value,str):c.data_type='s'
                c.font=Font(name='Calibri',size=11);c.alignment=Alignment(vertical='top',wrap_text=True)
                if isinstance(c.value,Decimal):c.number_format='#,##0.00'
                if hasattr(c.value,'hour'):c.number_format='dd/mm/yyyy hh:mm'
                elif hasattr(c.value,'year'):c.number_format='dd/mm/yyyy'
                if fila[0].row==cabecera:c.fill=PatternFill('solid',fgColor='0B526B');c.font=Font(name='Calibri',bold=True,color='FFFFFF')
                elif fila[0].row>cabecera and fila[0].row%2==0:c.fill=PatternFill('solid',fgColor='EDF5F8')
            hoja.row_dimensions[fila[0].row].height=42
        for col in hoja.columns:
            from openpyxl.utils import get_column_letter
            hoja.column_dimensions[get_column_letter(col[0].column)].width=23
        hoja.column_dimensions['A'].width=32
        hoja.row_dimensions[1].height=40;hoja.row_dimensions[cabecera].height=46
        hoja.sheet_properties.pageSetUpPr.fitToPage=True
        hoja.page_setup.orientation='landscape';hoja.page_setup.paperSize=hoja.PAPERSIZE_A4
        hoja.page_setup.fitToWidth=1;hoja.page_setup.fitToHeight=0;hoja.print_title_rows=f'1:{cabecera}'
    res.column_dimensions['B'].width=34;res.column_dimensions['I'].width=25
    res.row_dimensions[4].height=64;res.row_dimensions[6].height=70
    detalle.column_dimensions['E'].width=42;gasolina.column_dimensions['I'].width=68
    for fila in res.iter_rows(min_row=8,max_row=8+len(datos['grupos'])):fila[2].number_format='@';fila[7].number_format='0.0000'
    for fila in detalle.iter_rows(min_row=2):fila[2].number_format='@';fila[11].number_format='0.0000'
    salida=BytesIO();libro.save(salida);return salida.getvalue()
