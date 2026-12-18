"""What a merge keeps from each file besides its pages: named destinations, page labels, attachments, open action."""
from pathlib import Path

from pypdf.generic import ArrayObject, ByteStringObject, DictionaryObject, NameObject, TextStringObject


def _renamed(value, prefix):
    if isinstance(value, NameObject):
        return NameObject("/" + prefix + str(value)[1:])
    if isinstance(value, (TextStringObject, ByteStringObject)):
        return TextStringObject(prefix + (value.decode("latin-1") if isinstance(value, ByteStringObject) else str(value)))
    return value


def _rename_tree(node, prefix, seen, depth=0):
    """Put prefix in front of every name of a name tree, once for each node."""
    node = node.get_object()
    if not isinstance(node, DictionaryObject) or depth > 32 or id(node) in seen:
        return
    seen.add(id(node))
    listed = node.get("/Names")
    if listed is not None:
        listed = listed.get_object()
        for position in range(0, len(listed) - 1, 2):
            listed[position] = _renamed(listed[position].get_object(), prefix)
    limits = node.get("/Limits")
    if limits is not None:
        limits = limits.get_object()
        for position in range(len(limits)):
            limits[position] = _renamed(limits[position].get_object(), prefix)
    for kid in (node.get("/Kids") or []):
        _rename_tree(kid, prefix, seen, depth + 1)


def prefix_destinations(reader, prefix):
    """Put prefix in front of the named destinations of a file and of every link that uses one."""
    root = reader.root_object
    names = root.get("/Names")
    if names is not None and names.get_object().get("/Dests") is not None:
        _rename_tree(names.get_object()["/Dests"], prefix, set())
    old = root.get("/Dests")
    if old is not None:
        old = old.get_object()
        root[NameObject("/Dests")] = DictionaryObject({_renamed(key, prefix): value for key, value in dict.items(old)})
    for page in reader.pages:
        for annotation in page.get("/Annots") or []:
            annotation = annotation.get_object()
            if isinstance(annotation.get("/Dest"), (TextStringObject, ByteStringObject, NameObject)):
                annotation[NameObject("/Dest")] = _renamed(annotation["/Dest"], prefix)
            action = annotation.get("/A")
            action = action.get_object() if action is not None else None
            if isinstance(action, DictionaryObject) and action.get("/S") == "/GoTo" and "/D" in action:
                action[NameObject("/D")] = _renamed(action["/D"], prefix)


def labels_of(reader, pages):
    """Return the page label text of each of the given zero-based pages, or None when the file has no labels."""
    if "/PageLabels" not in reader.root_object:
        return None
    try:
        labels = reader.page_labels
    except Exception:
        return None
    return [labels[page] for page in pages]


def copy_attachments(reader, writer, used):
    """Copy the attached files of a PDF into the writer under names not in used."""
    try:
        attachments = reader.attachments
        for name, contents in attachments.items():
            for data in contents:
                unique, number = name, 2
                while unique in used:
                    unique = f"{Path(name).stem} ({number}){Path(name).suffix}"
                    number += 1
                used.add(unique)
                writer.add_attachment(unique, data)
    except Exception:
        return


def open_action(reader, pages, writer, start):
    """Return the open action of a file as an action for the merged file, or None.

    Only a jump to a page that is in the merged file is kept; pages holds the zero-based pages taken
    from the file, which begin at page start of the merged file.
    """
    action = reader.root_object.get("/OpenAction")
    action = action.get_object() if action is not None else None
    if isinstance(action, DictionaryObject) and action.get("/S") == "/GoTo":
        action = action.get("/D")
        action = action.get_object() if action is not None else None
    if not isinstance(action, ArrayObject) or not action:
        return None
    try:
        position = pages.index(reader.get_page_number(action[0].get_object()))
    except (ValueError, AttributeError, TypeError):
        return None
    return ArrayObject([writer.pages[start + position].indirect_reference, *action[1:]])
