"""Optional tweak: clothing costs nothing in Virtual Atelier. Patches its scripts in place, with backups.

A Virtual Atelier update removes the patch; the launcher's Health page notices and offers to reapply it.
"""
import shutil

from . import installer as m

MARK = '// FreeAtelierClothing'
VA = 'r6/scripts/virtual-atelier-full/'
STORE = VA + 'virtual-store/VirtualStoreController.reds'
CART = VA + 'core/systems/VirtualAtelierCartManager.reds'
EDITS = {
    STORE: ('  private final func SortVirtualStock() -> Void {\n',
            '    ' + MARK + '\n'
            '    let freeTotal: Float = 0.0;\n'
            '    for freeItem in this.virtualStock {\n'
            '      if freeItem.isClothing {\n'
            '        freeItem.price = 0.0;\n'
            '      };\n'
            '      freeTotal += freeItem.price;\n'
            '    };\n'
            '    this.totalItemsPrice = Cast<Int32>(freeTotal);\n\n'),
    # The quantity picker treats a price of zero as "cannot buy".
    CART: ('    if !IsDefined(stockItem) || stockItem.quantity <= 0 {\n      return 0;\n    };\n\n'
           '    let price: Int32 = Cast<Int32>(stockItem.price);\n    if price <= 0 {\n',
           None),
}
CART_FIX = ('    ' + MARK + '\n    if stockItem.isClothing {\n      return 100;\n    };\n\n')


def read(rel):
    return (m.G / rel).read_bytes().decode('utf-8')


def write(rel, text):
    (m.G / rel).write_bytes(text.encode('utf-8'))


def undo():
    for rel in EDITS:
        bk = m.W / 'backup/free_atelier' / rel
        if bk.exists():
            shutil.copy2(bk, m.G / rel)
    return 'Original Virtual Atelier scripts restored.'


def apply():
    if m.game_running():
        return 'Close Cyberpunk first. Nothing was changed.'
    if all(MARK in read(rel) for rel in EDITS):
        return 'Free clothing is already on.'
    for rel, (anchor, body) in EDITS.items():
        text = read(rel)
        crlf = '\r\n' in text
        plain = text.replace('\r\n', '\n')
        if plain.count(anchor) != 1:
            return f'Virtual Atelier changed, {rel} needs a new patch. Nothing was changed.'
        bk = m.W / 'backup/free_atelier' / rel
        bk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(m.G / rel, bk)
        if body is None:
            head, tail = anchor.split('    let price', 1)
            patched = head + CART_FIX + '    let price' + tail
        else:
            patched = anchor + body
        plain = plain.replace(anchor, patched)
        write(rel, plain.replace('\n', '\r\n') if crlf else plain)
    if m.compiles():
        return 'Clothing is now free in Virtual Atelier.'
    else:
        undo()
        return 'The patch did not compile, so it was undone.'



def installed():
    return all((m.G / rel).exists() for rel in EDITS)


def active():
    return installed() and all(MARK in read(rel) for rel in EDITS)
