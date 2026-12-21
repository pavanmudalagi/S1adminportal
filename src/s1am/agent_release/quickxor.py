"""QuickXorHash: the hash OneDrive for Business and SharePoint report for files (file.hashes.quickXorHash).

Port of Microsoft's reference algorithm (160-bit, shift 11, length folded into the last 8 bytes, base64). Used to tell
whether the file already in OneDrive is the one we downloaded, so the upload can be skipped.
The per-byte work is done as one XOR over every 160th byte (int.from_bytes folding), which is exact and fast enough
for installer-sized files in pure Python."""
import base64

WIDTH = 160
SHIFT = 11
_CELLS = 3            # 64 + 64 + 32 bits
_LAST_BITS = 32
_MASK = (1 << 64) - 1


def _xor_all(b):
    """XOR of every byte in b."""
    n = len(b)
    if not n:
        return 0
    size = 1
    while size < n:
        size *= 2
    v = int.from_bytes(b, "little")
    bits = size * 8
    while bits > 8:
        bits //= 2
        v = (v & ((1 << bits) - 1)) ^ (v >> bits)
    return v


class QuickXorHash:
    def __init__(self):
        self.data = [0] * _CELLS
        self.length = 0
        self.shift = 0

    def update(self, chunk):
        chunk = bytes(chunk)
        size = len(chunk)
        if not size:
            return
        index, offset = self.shift // 64, self.shift % 64
        for i in range(min(size, WIDTH)):
            last = index == _CELLS - 1
            cell_bits = _LAST_BITS if last else 64
            x = _xor_all(chunk[i::WIDTH])
            if offset <= cell_bits - 8:
                self.data[index] = (self.data[index] ^ (x << offset)) & _MASK
            else:
                nxt = 0 if last else index + 1
                self.data[index] = (self.data[index] ^ (x << offset)) & _MASK
                self.data[nxt] = (self.data[nxt] ^ (x >> (cell_bits - offset))) & _MASK
            offset += SHIFT
            while offset >= cell_bits:
                index = 0 if last else index + 1
                offset -= cell_bits
                last = index == _CELLS - 1
                cell_bits = _LAST_BITS if last else 64
        self.shift = (self.shift + SHIFT * (size % WIDTH)) % WIDTH
        self.length += size

    def digest(self):
        out = bytearray(20)
        for i in range(_CELLS - 1):
            out[i * 8:(i + 1) * 8] = self.data[i].to_bytes(8, "little")
        out[16:20] = self.data[_CELLS - 1].to_bytes(8, "little")[:4]
        for i, b in enumerate(self.length.to_bytes(8, "little")):
            out[12 + i] ^= b
        return bytes(out)

    def b64(self):
        return base64.b64encode(self.digest()).decode()
