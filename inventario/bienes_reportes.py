from decimal import Decimal
from io import BytesIO
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from .models import BienInventariable

CERO=Decimal("0.00")


def datos_valorizacion():
    bienes=list(BienInventariable.objects.select_related("responsable").order_by("categoria","nombre","pk"))
    totales={"HERRAMIENTA":CERO,"OFICINA":CERO}
    incluidos=[b for b in bienes if b.estado!="BAJA"]
    for bien in incluidos:
        if bien.valor_adquisicion is not None:totales[bien.categoria]+=bien.valor_adquisicion
    return dict(bienes=bienes,totales=totales,
        total=sum(totales.values(),CERO),
        pendientes=sum(b.valor_adquisicion is None for b in incluidos),
        corte=timezone.localtime())


def texto_excel(valor):
    if isinstance(valor,str) and valor.startswith(("=","+","-","@","\t","\r")):
        return "'"+valor
    return valor


def crear_excel_valorizacion(datos):
    libro=Workbook();resumen=libro.active;resumen.title="Resumen"
    resumen.append(["Equipos y herramientas · SIGOB","COP"])
    resumen.append(["Corte",datos["corte"].strftime("%d/%m/%Y %H:%M:%S")])
    resumen.append(["Categoría","Valor COP"])
    etiquetas={"HERRAMIENTA":"Herramientas (valor de adquisición)","OFICINA":"Equipos de oficina (valor de adquisición)"}
    for clave,valor in datos["totales"].items():resumen.append([etiquetas.get(clave,clave),float(valor)])
    resumen.append(["TOTAL CON VALORES REGISTRADOS",float(datos["total"])])
    resumen.append(["Bienes vigentes con valor pendiente",datos["pendientes"]])
    resumen.append(["Alcance","Solo equipos de oficina y herramientas; excluye bienes dados de baja."])
    resumen.append(["Base de valor","Valor de adquisición registrado; sin depreciación calculada."])
    resumen.append(["Valores pendientes","Los bienes sin valor no se consideran de valor cero; su importe queda por completar."])
    columnas=["Código","Categoría","Bien","Marca","Modelo","Serial","Fecha adquisición","Valor adquisición COP","Estado","Responsable","Ubicación","Factura referencia"]
    activos=libro.create_sheet("Equipos y herramientas");activos.append(columnas)
    bajas=libro.create_sheet("Bajas (excluidas)");bajas.append(columnas)
    for bien in datos["bienes"]:
        destino=bajas if bien.estado=="BAJA" else activos
        destino.append([texto_excel(bien.codigo),bien.get_categoria_display(),texto_excel(bien.nombre),texto_excel(bien.marca),
            texto_excel(bien.modelo),texto_excel(bien.serial),bien.fecha_adquisicion,
            float(bien.valor_adquisicion) if bien.valor_adquisicion is not None else None,bien.get_estado_display(),
            texto_excel(bien.responsable.nombre_completo if bien.responsable_id else ""),texto_excel(bien.ubicacion),texto_excel(bien.referencia_factura)])
    for h in libro:
        h.freeze_panes="A2"
        for celda in h[1]:celda.font=Font(bold=True,color="FFFFFF");celda.fill=PatternFill("solid",fgColor="0B4778")
        if h!=resumen:h.auto_filter.ref=h.dimensions
        for col in h.columns:
            letra=col[0].column_letter
            h.column_dimensions[letra].width=min(55,max(14,max(len(str(c.value or "")) for c in col)+2))
    for h in [activos,bajas]:
        for fila in h.iter_rows(min_row=2):fila[7].number_format='#,##0.00';fila[6].number_format='yyyy-mm-dd'
    for fila in resumen.iter_rows(min_row=4):
        if isinstance(fila[1].value,float):fila[1].number_format='#,##0.00'
    salida=BytesIO();libro.save(salida);return salida.getvalue()
