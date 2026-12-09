<?xml version="1.0" encoding="UTF-8"?>
<!--
  Archival units of the Archivio Storico Magnani (ES._Campione_<segnatura>_ASMagnani.xlsx):
  one workbook per archival unit, laid out as a card followed by a table of its components.

    row 1  "Unità archivistica - Nuova segnatura: D/119"
    row 2  physical description of the unit (Cartellina di cartone ... Contiene 1 busta e 62 cc.)
    row 3  "Vecchia segnatura: ..." (column A) and "Cronologia: 1911-1919" (column E)
    row 4  table header: N° ORDINE, SEGNATURA SOTTOUNITÀ, CARTIERA, DATI CAMPIONE,
           DESCRIZIONE - MOTIVO FILIGRANA, NOTE, FOTO 1..3
    row 5+ one component per row (N° ORDINE)

  The neutral source XML takes row 1 as the column header, so the unit signature is read from
  /source/columns and the table header is found as the row whose first cell is "N° ORDINE".
  Table columns are matched by header text (not position), empty cells and Excel errors
  (#VALUE!, the in-cell photos) are left out.

  The unit has 1:n components. lynx run (ids:) gives each unit and each component a stable
  numeric <ID> from registries/archival_ids.yaml, used in the URIs instead of the signature or
  the order number.

  main output (mappings/e78_archival_unit.yaml):

    <archive>
      <unit>
        <ID>2</ID>                              added by lynx run (ids)
        <Segnatura>D/119</Segnatura>
        <Vecchia_segnatura>...</Vecchia_segnatura>
        <Descrizione>...</Descrizione>
        <Cronologia>1911-1919</Cronologia>      begin / end added by lynx run (dates)
        <Numero_componenti>1</Numero_componenti>
        <component index="5">                  index: row of the sheet
          <ID>3</ID>                            added by lynx run (ids)
          <Numero_ordine>63</Numero_ordine>
          <Segnatura_sottounita>...</Segnatura_sottounita>
          <Cartiera code="s-frediano">S. Frediano</Cartiera>
          <Dati_campione>...</Dati_campione>
          <Filigrana>...</Filigrana>
          <Note>...</Note>
        </component>
      </unit>
    </archive>
-->
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
    <xsl:output method="xml" encoding="UTF-8" indent="yes" />
    <xsl:param name="output_mode" select="'main'" />

    <xsl:variable name="lower" select="'abcdefghijklmnopqrstuvwxyzàèéìòù'" />
    <xsl:variable name="upper" select="'ABCDEFGHIJKLMNOPQRSTUVWXYZÀÈÉÌÒÙ'" />

    <!-- the table header row and the component rows after it -->
    <xsl:variable name="header"
        select="(/source/rows/row[starts-with(translate(normalize-space(cell[@index='0']), $lower, $upper), 'N° ORDINE')
                                  or starts-with(translate(normalize-space(cell[@index='0']), $lower, $upper), 'N. ORDINE')])[1]" />
    <xsl:variable name="data_rows"
        select="$header/following-sibling::row[normalize-space(cell[@index='0']) and normalize-space(cell[@index='0']) != '#VALUE!']" />

    <!-- unit signature: "Unità archivistica - Nuova segnatura: D/119" -->
    <xsl:variable name="title" select="normalize-space(/source/columns/column[@index='0'])" />
    <xsl:variable name="segnatura">
        <xsl:call-template name="after-colon"><xsl:with-param name="text" select="$title" /></xsl:call-template>
    </xsl:variable>

    <!-- card rows before the table header -->
    <xsl:variable name="card" select="/source/rows/row[not($header) or following-sibling::row[count(. | $header) = 1]]" />

    <xsl:template match="/">
        <xsl:choose>
            <xsl:when test="$output_mode='csv'"><xsl:call-template name="csv-output" /></xsl:when>
            <xsl:when test="$output_mode='relations'"><archive /></xsl:when>
            <xsl:otherwise><xsl:call-template name="main-output" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>

    <xsl:template name="main-output">
        <archive>
            <xsl:if test="string($segnatura)">
                <unit>
                    <Segnatura><xsl:value-of select="$segnatura" /></Segnatura>
                    <xsl:for-each select="$card/cell[normalize-space(.)]">
                        <xsl:variable name="text" select="normalize-space(.)" />
                        <xsl:variable name="key" select="translate(substring-before($text, ':'), $lower, $upper)" />
                        <xsl:variable name="value">
                            <xsl:call-template name="after-colon"><xsl:with-param name="text" select="$text" /></xsl:call-template>
                        </xsl:variable>
                        <xsl:choose>
                            <xsl:when test="contains($key, 'VECCHIA SEGNATURA')">
                                <xsl:if test="string($value) and translate($value, $lower, $upper) != 'NON PRESENTE'">
                                    <Vecchia_segnatura><xsl:value-of select="$value" /></Vecchia_segnatura>
                                </xsl:if>
                            </xsl:when>
                            <xsl:when test="contains($key, 'CRONOLOGIA')">
                                <xsl:if test="string($value)"><Cronologia><xsl:value-of select="$value" /></Cronologia></xsl:if>
                            </xsl:when>
                            <xsl:when test="$text = '#VALUE!'" />
                            <!-- the line without a label is the physical description of the unit -->
                            <xsl:when test="not(contains($text, ':')) or string-length(substring-before($text, ':')) &gt; 40">
                                <Descrizione><xsl:value-of select="." /></Descrizione>
                            </xsl:when>
                        </xsl:choose>
                    </xsl:for-each>
                    <Numero_componenti><xsl:value-of select="count($data_rows)" /></Numero_componenti>
                    <xsl:for-each select="$data_rows">
                        <xsl:call-template name="component" />
                    </xsl:for-each>
                </unit>
            </xsl:if>
        </archive>
    </xsl:template>

    <xsl:template name="component">
        <xsl:variable name="ordine" select="normalize-space(cell[@index='0'])" />
        <component index="{@index}">
            <Numero_ordine><xsl:value-of select="$ordine" /></Numero_ordine>
            <xsl:for-each select="cell[@index != '0'][normalize-space(.) and normalize-space(.) != '#VALUE!']">
                <xsl:variable name="index" select="@index" />
                <xsl:variable name="label" select="translate(normalize-space($header/cell[@index=$index]), $lower, $upper)" />
                <xsl:variable name="name">
                    <xsl:choose>
                        <xsl:when test="contains($label, 'SEGNATURA')">Segnatura_sottounita</xsl:when>
                        <xsl:when test="contains($label, 'CARTIERA')">Cartiera</xsl:when>
                        <xsl:when test="contains($label, 'DATI CAMPIONE')">Dati_campione</xsl:when>
                        <xsl:when test="contains($label, 'FILIGRANA')">Filigrana</xsl:when>
                        <xsl:when test="starts-with($label, 'NOTE')">Note</xsl:when>
                        <xsl:when test="starts-with($label, 'FOTO')" />
                        <!-- a column added later is kept, with its header, for the mapping to pick up -->
                        <xsl:when test="string($label)">Altro</xsl:when>
                    </xsl:choose>
                </xsl:variable>
                <xsl:if test="string($name)">
                    <xsl:element name="{$name}">
                        <!-- paper mill key for its URI: "S. Lorenzo" -> s-lorenzo -->
                        <xsl:if test="$name = 'Cartiera'">
                            <xsl:attribute name="code">
                                <xsl:value-of select="translate(translate(normalize-space(translate(., '.,;:/()', '       ')), ' ', '-'), $upper, $lower)" />
                            </xsl:attribute>
                        </xsl:if>
                        <xsl:if test="$name = 'Altro'"><xsl:attribute name="colonna"><xsl:value-of select="normalize-space($header/cell[@index=$index])" /></xsl:attribute></xsl:if>
                        <xsl:choose>
                            <!-- free texts keep their line breaks (Dati campione is one item per line) -->
                            <xsl:when test="$name = 'Dati_campione' or $name = 'Filigrana' or $name = 'Note' or $name = 'Altro'">
                                <xsl:call-template name="trim"><xsl:with-param name="text" select="string(.)" /></xsl:call-template>
                            </xsl:when>
                            <xsl:otherwise><xsl:value-of select="normalize-space(.)" /></xsl:otherwise>
                        </xsl:choose>
                    </xsl:element>
                </xsl:if>
            </xsl:for-each>
        </component>
    </xsl:template>

    <!-- one CSV line per component, with the unit fields repeated -->
    <xsl:template name="csv-output">
        <csv>
            <row>
                <cell>Segnatura</cell><cell>Cronologia</cell>
                <xsl:for-each select="$header/cell"><cell><xsl:value-of select="normalize-space(.)" /></cell></xsl:for-each>
            </row>
            <xsl:variable name="cronologia">
                <xsl:for-each select="$card/cell[contains(translate(., $lower, $upper), 'CRONOLOGIA')]">
                    <xsl:call-template name="after-colon"><xsl:with-param name="text" select="normalize-space(.)" /></xsl:call-template>
                </xsl:for-each>
            </xsl:variable>
            <xsl:for-each select="$data_rows">
                <row>
                    <cell><xsl:value-of select="$segnatura" /></cell>
                    <cell><xsl:value-of select="$cronologia" /></cell>
                    <xsl:for-each select="cell"><cell><xsl:value-of select="." /></cell></xsl:for-each>
                </row>
            </xsl:for-each>
        </csv>
    </xsl:template>

    <xsl:template name="after-colon">
        <xsl:param name="text" />
        <xsl:choose>
            <xsl:when test="contains($text, ':')"><xsl:value-of select="normalize-space(substring-after($text, ':'))" /></xsl:when>
            <xsl:otherwise><xsl:value-of select="normalize-space($text)" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>

    <!-- leading and trailing blanks and line breaks removed, inner line breaks kept -->
    <xsl:template name="trim">
        <xsl:param name="text" />
        <xsl:variable name="ws" select="'&#9;&#10;&#13; '" />
        <xsl:choose>
            <xsl:when test="string-length($text) and contains($ws, substring($text, 1, 1))">
                <xsl:call-template name="trim"><xsl:with-param name="text" select="substring($text, 2)" /></xsl:call-template>
            </xsl:when>
            <xsl:when test="string-length($text) and contains($ws, substring($text, string-length($text)))">
                <xsl:call-template name="trim"><xsl:with-param name="text" select="substring($text, 1, string-length($text) - 1)" /></xsl:call-template>
            </xsl:when>
            <xsl:otherwise><xsl:value-of select="$text" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>

</xsl:stylesheet>
