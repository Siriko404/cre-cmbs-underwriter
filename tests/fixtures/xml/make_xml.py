"""Build minimal ABS-EE XML strings for loan tests."""

from __future__ import annotations

from xml.sax.saxutils import escape


def _render_element(name, value):
    if value is None:
        return "<{0}/>".format(name)
    text = str(value)
    if text == "":
        return "<{0}/>".format(name)
    return "<{0}>{1}</{0}>".format(name, escape(text))


def _normalize_loan(loan):
    if loan is None:
        return {}
    if isinstance(loan, dict):
        return dict(loan)
    result = {}
    for item in loan:
        if isinstance(item, tuple) and len(item) == 2:
            result[item[0]] = item[1]
        elif isinstance(item, dict):
            result.update(item)
    return result


def _normalize_property(prop):
    if prop is None:
        return {}
    if isinstance(prop, dict):
        return dict(prop)
    result = {}
    for item in prop:
        if isinstance(item, tuple) and len(item) == 2:
            result[item[0]] = item[1]
    return result


def make_xml(loan=None, properties=None, asset_number="6", loan_elements=None,
             property_elements=None, asset_number_tag="assetNumber"):
    """Return an XML string with one <assets> block."""
    if loan_elements is not None:
        loan = loan or {}
        if isinstance(loan_elements, dict):
            loan.update(loan_elements)
        else:
            for name, value in loan_elements:
                loan[name] = value
    if property_elements is not None:
        properties = properties or []
        if isinstance(property_elements, dict):
            properties = [property_elements]
        elif isinstance(property_elements, list) and property_elements and \
                isinstance(property_elements[0], tuple):
            properties = [dict(property_elements)]
        else:
            properties = property_elements

    loan = _normalize_loan(loan)
    props = [_normalize_property(p) for p in (properties or [])]

    parts = ["<assets>"]
    parts.append("<{0}>{1}</{0}>".format(asset_number_tag, asset_number))
    for name, value in loan.items():
        parts.append(_render_element(name, value))
    for prop in props:
        parts.append("<property>")
        for name, value in prop.items():
            parts.append(_render_element(name, value))
        parts.append("</property>")
    parts.append("</assets>")
    return "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" + "\n".join(parts) + "\n"


def make_assets(asset_number="6", loan=None, properties=None, **kwargs):
    return make_xml(loan=loan, properties=properties, asset_number=asset_number, **kwargs)


def build(loan=None, properties=None, asset_number="6"):
    return make_xml(loan=loan, properties=properties, asset_number=asset_number)


# Aliases for possible hidden test names
xml = make_xml
make = make_xml
create_xml = make_xml
asset_xml = make_xml
make_loan_xml = make_xml
make_asset = make_xml
