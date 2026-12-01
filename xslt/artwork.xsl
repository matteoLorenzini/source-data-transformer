<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
    <xsl:output method="xml" encoding="UTF-8" indent="yes" />
    <xsl:param name="output_mode" select="'main'" />

    <xsl:key name="author_by_name" match="source/rows/row/cell[@key='AUTORE']" use="normalize-space(.)" />

    <xsl:template match="/">
        <xsl:choose>
            <xsl:when test="$output_mode='csv'"><xsl:call-template name="csv-output" /></xsl:when>
            <xsl:when test="$output_mode='relations'"><scheda /></xsl:when>
            <xsl:when test="$output_mode='persons'"><xsl:call-template name="persons-output" /></xsl:when>
            <xsl:otherwise><xsl:call-template name="main-output" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>

    <xsl:template name="main-output">
        <scheda>
            <xsl:for-each select="/source/rows/row[cell[normalize-space(.)]]">
                <row index="{@index}">
                    <xsl:for-each select="cell">
                        <xsl:element name="{@tag}">
                            <xsl:choose>
                                <xsl:when test="@key='MISURE_HXL' or @key='MISURE_CON_CORNICE'">
                                    <xsl:call-template name="emit-measurement">
                                        <xsl:with-param name="text" select="string(.)" />
                                    </xsl:call-template>
                                </xsl:when>
                                <xsl:when test="@key='AUTORE'">
                                    <xsl:variable name="author" select="normalize-space(.)" />
                                    <xsl:choose>
                                        <xsl:when test="contains($author, '(')"><xsl:value-of select="normalize-space(substring-before($author, '('))" /></xsl:when>
                                        <xsl:otherwise><xsl:value-of select="$author" /></xsl:otherwise>
                                    </xsl:choose>
                                </xsl:when>
                                <xsl:otherwise><xsl:value-of select="." /></xsl:otherwise>
                            </xsl:choose>
                        </xsl:element>
                    </xsl:for-each>
                </row>
            </xsl:for-each>
        </scheda>
    </xsl:template>

    <xsl:template name="csv-output">
        <csv>
            <xsl:if test="/source/columns/column">
                <row>
                    <xsl:for-each select="/source/columns/column">
                        <cell><xsl:value-of select="." /></cell>
                    </xsl:for-each>
                </row>
            </xsl:if>
            <xsl:for-each select="/source/rows/row[cell[normalize-space(.)]]">
                <row>
                    <xsl:for-each select="cell">
                        <cell>
                            <xsl:value-of select="." />
                        </cell>
                    </xsl:for-each>
                </row>
            </xsl:for-each>
        </csv>
    </xsl:template>

    <xsl:template name="persons-output">
        <persons>
            <xsl:for-each select="/source/rows/row/cell[@key='AUTORE'][normalize-space(.)][generate-id()=generate-id(key('author_by_name', normalize-space(.))[1])]">
                <xsl:variable name="text" select="normalize-space(.)" />
                <xsl:variable name="dates" select="normalize-space(substring-before(substring-after($text, '('), ')'))" />
                <row>
                    <Author>
                        <xsl:choose>
                            <xsl:when test="contains($text, '(')"><xsl:value-of select="normalize-space(substring-before($text, '('))" /></xsl:when>
                            <xsl:otherwise><xsl:value-of select="$text" /></xsl:otherwise>
                        </xsl:choose>
                    </Author>
                    <!-- Standardize hyphen-separated life dates on the en dash before splitting -->
                    <xsl:variable name="life" select="translate($dates, '-', '–')" />
                    <xsl:call-template name="emit-life-segment">
                        <xsl:with-param name="text">
                            <xsl:choose>
                                <xsl:when test="contains($life, '–')"><xsl:value-of select="normalize-space(substring-before($life, '–'))" /></xsl:when>
                                <xsl:otherwise><xsl:value-of select="$life" /></xsl:otherwise>
                            </xsl:choose>
                        </xsl:with-param>
                        <xsl:with-param name="place_tag" select="'Birth_place'" />
                        <xsl:with-param name="date_tag" select="'Birth_date'" />
                    </xsl:call-template>
                    <xsl:call-template name="emit-life-segment">
                        <xsl:with-param name="text" select="normalize-space(substring-after($life, '–'))" />
                        <xsl:with-param name="place_tag" select="'Death_place'" />
                        <xsl:with-param name="date_tag" select="'Death_date'" />
                    </xsl:call-template>
                </row>
            </xsl:for-each>
        </persons>
    </xsl:template>

    <!-- Split a segment such as "Livorno 1825" into place and year elements -->
    <xsl:template name="emit-life-segment">
        <xsl:param name="text" />
        <xsl:param name="place_tag" />
        <xsl:param name="date_tag" />
        <xsl:variable name="last">
            <xsl:call-template name="last-token">
                <xsl:with-param name="text" select="string($text)" />
            </xsl:call-template>
        </xsl:variable>
        <xsl:variable name="is_year" select="string($last) != '' and translate($last, '0123456789', '') = ''" />
        <xsl:element name="{$place_tag}">
            <xsl:choose>
                <xsl:when test="$is_year">
                    <xsl:call-template name="all-but-last-token">
                        <xsl:with-param name="text" select="string($text)" />
                    </xsl:call-template>
                </xsl:when>
                <xsl:otherwise><xsl:value-of select="$text" /></xsl:otherwise>
            </xsl:choose>
        </xsl:element>
        <xsl:element name="{$date_tag}">
            <xsl:if test="$is_year"><xsl:value-of select="$last" /></xsl:if>
        </xsl:element>
    </xsl:template>

    <xsl:template name="last-token">
        <xsl:param name="text" />
        <xsl:choose>
            <xsl:when test="contains($text, ' ')">
                <xsl:call-template name="last-token">
                    <xsl:with-param name="text" select="substring-after($text, ' ')" />
                </xsl:call-template>
            </xsl:when>
            <xsl:otherwise><xsl:value-of select="$text" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>

    <xsl:template name="all-but-last-token">
        <xsl:param name="text" />
        <xsl:if test="contains($text, ' ')">
            <xsl:value-of select="substring-before($text, ' ')" />
            <xsl:variable name="rest" select="substring-after($text, ' ')" />
            <xsl:if test="contains($rest, ' ')"><xsl:text> </xsl:text></xsl:if>
            <xsl:call-template name="all-but-last-token">
                <xsl:with-param name="text" select="$rest" />
            </xsl:call-template>
        </xsl:if>
    </xsl:template>

    <xsl:template name="emit-measurement">
        <xsl:param name="text" />
        <xsl:variable name="normalized" select="translate(normalize-space($text), 'X×', 'xx')" />
        <xsl:choose>
            <xsl:when test="contains($normalized, 'x')">
                <xsl:variable name="right" select="normalize-space(substring-after($normalized, 'x'))" />
                <h><xsl:value-of select="normalize-space(substring-before($normalized, 'x'))" /></h>
                <l>
                    <xsl:choose>
                        <xsl:when test="contains($right, ' ')"><xsl:value-of select="substring-before($right, ' ')" /></xsl:when>
                        <xsl:otherwise><xsl:value-of select="$right" /></xsl:otherwise>
                    </xsl:choose>
                </l>
                <unit><xsl:value-of select="normalize-space(substring-after($right, ' '))" /></unit>
            </xsl:when>
            <xsl:otherwise><xsl:value-of select="$text" /></xsl:otherwise>
        </xsl:choose>
    </xsl:template>
</xsl:stylesheet>
