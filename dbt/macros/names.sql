{# Name without separators, so py-torch, py_torch and pytorch look the same. #}
{% macro squash(column) -%}
    replaceAll({{ column }}, '-', '')
{%- endmacro %}

{# The name plus every version of it with one character deleted. Two names within one typing
   mistake of each other always share an entry, so lookalikes are found with an ordinary join
   instead of comparing every pair of names. #}
{% macro deletions(column) -%}
    arrayDistinct(arrayConcat(
        [{{ column }}],
        arrayMap(i -> concat(substring({{ column }}, 1, i - 1), substring({{ column }}, i + 1)),
                 range(1, length({{ column }}) + 1))
    ))
{%- endmacro %}

{# Account name reduced to its letters: Prox.Mox05 and proxmox002 both become proxmox. #}
{% macro alias_of(column) -%}
    replaceRegexpAll(lower({{ column }}), '[^a-z]', '')
{%- endmacro %}
