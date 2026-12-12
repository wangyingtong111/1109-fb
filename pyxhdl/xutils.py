from .common_defs import *
from .decorators import *
from .emitter import *
from .pyxhdl import *
from .types import *
from .utils import *
from .vars import *
from . import xlib as XL


# Status codes returned by read(). The status is independent from the value,
# so a valid zero can be distinguished from an out-of-range or not-yet-written
# element.
READ_VALID = 0
READ_PENDING = 1
READ_OUT_OF_RANGE = 2

READ_STATUS_BITS = 2
READ_STATUS = Uint(READ_STATUS_BITS)


def _xname(base):
  return XL.generate_name(f'XU_{base}')


def _read_indices(indices):
  if len(indices) == 1 and isinstance(indices[0], (list, tuple)):
    return tuple(indices[0])

  return indices


def _read_shape(src):
  if not isinstance(src, Value):
    fatal(f'Array read requires an HDL value: {src}', exc=ValueError)

  return src.dtype.array_shape


def _read_bounds(ix, size, axis):
  if isinstance(ix, Value):
    nix = ix if isinstance(ix.dtype, Integer) else XL.cast(ix, Integer())
    bounds = []
    if not isinstance(ix.dtype, (Uint, Bits)):
      bounds.append(nix >= 0)
    bounds.append(nix < size)

    return nix, bounds

  if isinstance(ix, int):
    nix = size + ix if ix < 0 else ix
    if 0 <= nix < size:
      return nix, []

    return None, None

  fatal(f'Invalid index for array axis {axis}: {ix}', exc=ValueError)


# Read an array element by index, reporting its state.
#
# `src` is indexed against its actual dtype shape, not the width of the index
# expression. This lets the same reading code observe arrays having different
# lengths. One index must be supplied for every addressed axis. A partial
# index set returns the addressed sub-array.
#
# The returned status is one of READ_VALID, READ_PENDING or
# READ_OUT_OF_RANGE:
#   - READ_VALID: all indices are within the array shape and, when a validity
#     mask is supplied, the addressed element carries business data.
#   - READ_PENDING: all indices are within the array shape, but the addressed
#     element is marked as not yet carrying business data.
#   - READ_OUT_OF_RANGE: at least one index is outside the array shape. No
#     array element is accessed in this case.
#
# `defval` is returned for READ_PENDING and READ_OUT_OF_RANGE reads. It
# defaults to zero. The optional `valid` mask can be shaped as `src`, or be a
# plain bit vector with one bit per element of the first array axis.
@hdl
def read(src, *indices, defval=None, valid=None, default=None) -> tuple[Value, Value]:
  if defval is not None and default is not None:
    fatal(f'Both defval and default were supplied', exc=ValueError)

  value, status = _read(src, _read_indices(indices),
                        defval=defval if default is None else default,
                        valid=valid, only_status=False)

  return value, status


@hdl
def _read(src, indices, defval=None, valid=None, only_status=False) -> tuple[Value, Value]:
  ashape = _read_shape(src)
  if not indices:
    fatal(f'Missing array indices for a shape {ashape}', exc=ValueError)
  if len(indices) > len(ashape):
    fatal(f'Too many indices {indices} for a shape {ashape}', exc=ValueError)

  has_mask = isinstance(valid, Value)
  if not has_mask and valid is not None:
    fatal(f'Invalid validity mask: {valid}', exc=ValueError)

  bit_mask = False
  if has_mask:
    vshape = valid.dtype.array_shape
    if vshape == ashape:
      pass
    elif (ashape and not vshape and valid.dtype.has_bits and
          valid.dtype.nbits is not None and valid.dtype.nbits == ashape[0]):
      bit_mask = True
    else:
      fatal(f'Validity mask shape mismatch: {vshape} vs. {ashape}',
            exc=ValueError)
    if len(indices) != len(ashape):
      fatal(f'Validity mask requires a full index set: {indices} vs. {ashape}',
            exc=ValueError)

  elem = src.dtype.new_shape(*src.dtype.full_shape[len(indices): ])
  init = 0 if defval is None else defval

  if only_status:
    value = None
  else:
    value = mkwire(elem, name=_xname('read'))
  status = mkwire(READ_STATUS, name=_xname('read_st'))

  cindices, bounds, dynamic, static_oor = [], [], False, False
  for axis, ix in enumerate(indices):
    nix, axis_bounds = _read_bounds(ix, ashape[axis], axis)
    if axis_bounds is None:
      static_oor = True
      break

    cindices.append(nix)
    if axis_bounds:
      dynamic = True
      bounds.extend(axis_bounds)

  if static_oor:
    if not only_status:
      value = init
    status = READ_OUT_OF_RANGE

    return value, status

  svalue = src[tuple(cindices)]
  if has_mask:
    mvalue = valid[cindices[0]] if bit_mask else valid[tuple(cindices)]
    present = mvalue if isinstance(mvalue.dtype, Bool) else mvalue != 0
  else:
    present = None

  dvalid, dother = (None, None) if only_status else (svalue, init)

  if dynamic:
    in_bounds = bounds[0]
    for bound in bounds[1: ]:
      in_bounds = in_bounds.And(bound)

    if has_mask:
      if in_bounds:
        if present:
          value, status = dvalid, READ_VALID
        else:
          value, status = dother, READ_PENDING
      else:
        value, status = dother, READ_OUT_OF_RANGE
    else:
      if in_bounds:
        value, status = dvalid, READ_VALID
      else:
        value, status = dother, READ_OUT_OF_RANGE
  elif has_mask:
    if present:
      value, status = dvalid, READ_VALID
    else:
      value, status = dother, READ_PENDING
  else:
    value, status = dvalid, READ_VALID

  return value, status


# Return only the state of the `src` array element addressed by `indices`.
@hdl
def read_status(src, *indices, valid=None) -> Value:
  _, status = _read(src, _read_indices(indices), valid=valid, only_status=True)

  return status


@hdl
def snap(value) -> Value:
  svalue = mkwire(value.dtype, name=_xname('snap'))

  svalue = value

  return svalue


@hdl
def bit_swap(src) -> Value:
  result = mkwire(src.dtype, name=_xname('bit_swap'))
  for i in range(result.dtype.nbits):
    result[i] = src[result.dtype.nbits - 1 - i]

  return result


@hdl
def select(src, idxseq) -> Value:
  indices = tuple(idxseq)
  if not indices:
    fatal(f'Empty index set', exc=ValueError)

  shape = (len(indices),) + src.dtype.shape[1: ]

  result = mkwire(src.dtype.new_shape(*shape), name=_xname('select'))
  for i, pos in enumerate(indices):
    result[i] = src[pos]

  return result


@hdl
def split(src, *sizes, base=0) -> tuple[Value]:
  tsize = base + sum(sizes)
  if tsize > src.dtype.shape[0]:
    fatal(f'Cannot split {sizes} with base {base} from a source shape {src.dtype.shape}',
          exc=ValueError)

  values, pos = [], base
  for size in sizes:
    shape = (size,) + src.dtype.shape[1: ]
    svalue = mkwire(src.dtype.new_shape(*shape), name=_xname('split'))

    svalue = src[pos: pos + size]
    values.append(svalue)

    del svalue

    pos += size

  return tuple(values)


def bitfill(bitval, n):
  bitstr = str(bitval) if not isinstance(bitval, str) else bitval
  if bitstr not in VALID_BITS:
    fatal(f'Unknow bit value: {bitstr}')

  return '0b' + bitstr * n


def common_attributes(**kwargs):
  return {
    '$common': {
      **kwargs,
    },
  }

