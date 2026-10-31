#!/usr/bin/env python3
"""snap_disasm.py - JerryScript snapshot v17 (commit d08b46d1) disassembler / literal dumper. Stdlib only.

Usage:
  snap_disasm.py FILE...            header + functions + literals + CBC disassembly
  snap_disasm.py --lits FILE...     only the literal table (strings / numbers)
  snap_disasm.py --header FILE...   only the header line
  options: --float32 / --float64 force the number literal width (default: inferred from table gaps)

Format facts (all from jerryscript d08b46d1, see docs/jerry-toolchain.md):
  header  = magic 'JRRY', version 17, global_flags, lit_table_offset, number_of_funcs, func_offsets[]
            (jerry-core/api/jerry-snapshot.h:24-34); func offsets lowest bit = eval context.
  global_flags bit0 HAS_REGEX_LITERAL, bit1 HAS_CLASS_LITERAL, bit8 FOUR_BYTE_CPOINTER (jerry-snapshot.h:49-56).
  function = ecma_compiled_code_t {u16 size(<<3 bytes), u16 refs, u16 status_flags} + cbc_uint8/16_arguments_t
            (parser/js/byte-code.h:647-671), then (literal_end-register_end) u32 ecma_value_t literals,
            then byte code, then (if non-strict arguments needed) argument_end u32 argument names at the end.
  literal value with (v&7)==7 is a snapshot offset: table offset = v>>4, bit3 = number
            (ecma/base/ecma-literal-storage.c:216-231); strings are u16 len + UTF-8, 2-byte aligned.
  opcode table below is generated from parser/js/byte-code.h CBC_OPCODE_LIST / CBC_EXT_OPCODE_LIST
  (name, cbc flags: 0x01 literal arg, 0x02 literal arg2, 0x04 byte arg, 0x08 branch arg, 0x10 forward/pop).
"""
import struct, sys

CBC = [
    ("EXT_OPCODE", 0x00),  # 0
    ("JUMP_FORWARD", 0x18),  # 1
    ("JUMP_FORWARD_2", 0x18),  # 2
    ("JUMP_FORWARD_3", 0x18),  # 3
    ("POP", 0x00),  # 4
    ("JUMP_BACKWARD", 0x08),  # 5
    ("JUMP_BACKWARD_2", 0x08),  # 6
    ("JUMP_BACKWARD_3", 0x08),  # 7
    ("POP_BLOCK", 0x00),  # 8
    ("BRANCH_IF_TRUE_FORWARD", 0x18),  # 9
    ("BRANCH_IF_TRUE_FORWARD_2", 0x18),  # 10
    ("BRANCH_IF_TRUE_FORWARD_3", 0x18),  # 11
    ("THROW", 0x00),  # 12
    ("BRANCH_IF_TRUE_BACKWARD", 0x08),  # 13
    ("BRANCH_IF_TRUE_BACKWARD_2", 0x08),  # 14
    ("BRANCH_IF_TRUE_BACKWARD_3", 0x08),  # 15
    ("CONTEXT_END", 0x00),  # 16
    ("BRANCH_IF_FALSE_FORWARD", 0x18),  # 17
    ("BRANCH_IF_FALSE_FORWARD_2", 0x18),  # 18
    ("BRANCH_IF_FALSE_FORWARD_3", 0x18),  # 19
    ("CREATE_OBJECT", 0x00),  # 20
    ("BRANCH_IF_FALSE_BACKWARD", 0x08),  # 21
    ("BRANCH_IF_FALSE_BACKWARD_2", 0x08),  # 22
    ("BRANCH_IF_FALSE_BACKWARD_3", 0x08),  # 23
    ("SET_PROPERTY", 0x01),  # 24
    ("JUMP_FORWARD_EXIT_CONTEXT", 0x18),  # 25
    ("JUMP_FORWARD_EXIT_CONTEXT_2", 0x18),  # 26
    ("JUMP_FORWARD_EXIT_CONTEXT_3", 0x18),  # 27
    ("CREATE_ARRAY", 0x00),  # 28
    ("BRANCH_IF_LOGICAL_TRUE", 0x18),  # 29
    ("BRANCH_IF_LOGICAL_TRUE_2", 0x18),  # 30
    ("BRANCH_IF_LOGICAL_TRUE_3", 0x18),  # 31
    ("ARRAY_APPEND", 0x14),  # 32
    ("BRANCH_IF_LOGICAL_FALSE", 0x18),  # 33
    ("BRANCH_IF_LOGICAL_FALSE_2", 0x18),  # 34
    ("BRANCH_IF_LOGICAL_FALSE_3", 0x18),  # 35
    ("PUSH_ELISION", 0x00),  # 36
    ("BRANCH_IF_STRICT_EQUAL", 0x18),  # 37
    ("BRANCH_IF_STRICT_EQUAL_2", 0x18),  # 38
    ("BRANCH_IF_STRICT_EQUAL_3", 0x18),  # 39
    ("PUSH_LITERAL", 0x01),  # 40
    ("PUSH_TWO_LITERALS", 0x03),  # 41
    ("PUSH_THREE_LITERALS", 0x02),  # 42
    ("PUSH_UNDEFINED", 0x00),  # 43
    ("PUSH_TRUE", 0x00),  # 44
    ("PUSH_FALSE", 0x00),  # 45
    ("PUSH_NULL", 0x00),  # 46
    ("PUSH_THIS", 0x00),  # 47
    ("PUSH_THIS_LITERAL", 0x01),  # 48
    ("PUSH_NUMBER_0", 0x00),  # 49
    ("PUSH_NUMBER_POS_BYTE", 0x04),  # 50
    ("PUSH_NUMBER_NEG_BYTE", 0x04),  # 51
    ("PUSH_PROP", 0x00),  # 52
    ("PUSH_PROP_LITERAL", 0x01),  # 53
    ("PUSH_PROP_LITERAL_LITERAL", 0x03),  # 54
    ("PUSH_PROP_THIS_LITERAL", 0x01),  # 55
    ("PUSH_IDENT_REFERENCE", 0x01),  # 56
    ("PUSH_PROP_REFERENCE", 0x00),  # 57
    ("PUSH_PROP_LITERAL_REFERENCE", 0x01),  # 58
    ("PUSH_PROP_LITERAL_LITERAL_REFERENCE", 0x03),  # 59
    ("PUSH_PROP_THIS_LITERAL_REFERENCE", 0x01),  # 60
    ("NEW", 0x14),  # 61
    ("NEW0", 0x00),  # 62
    ("NEW1", 0x00),  # 63
    ("EVAL", 0x00),  # 64
    ("DEFINE_VARS", 0x01),  # 65
    ("INITIALIZE_VAR", 0x03),  # 66
    ("INITIALIZE_VARS", 0x03),  # 67
    ("SET_BYTECODE_PTR", 0x00),  # 68
    ("RETURN", 0x00),  # 69
    ("RETURN_WITH_BLOCK", 0x00),  # 70
    ("RETURN_WITH_LITERAL", 0x01),  # 71
    ("SET_LITERAL_PROPERTY", 0x03),  # 72
    ("BREAKPOINT_ENABLED", 0x00),  # 73
    ("BREAKPOINT_DISABLED", 0x00),  # 74
    ("PLUS", 0x00),  # 75
    ("PLUS_LITERAL", 0x01),  # 76
    ("NEGATE", 0x00),  # 77
    ("NEGATE_LITERAL", 0x01),  # 78
    ("LOGICAL_NOT", 0x00),  # 79
    ("LOGICAL_NOT_LITERAL", 0x01),  # 80
    ("BIT_NOT", 0x00),  # 81
    ("BIT_NOT_LITERAL", 0x01),  # 82
    ("VOID", 0x00),  # 83
    ("VOID_LITERAL", 0x01),  # 84
    ("TYPEOF", 0x00),  # 85
    ("TYPEOF_IDENT", 0x01),  # 86
    ("BIT_OR", 0x00),  # 87
    ("BIT_OR_RIGHT_LITERAL", 0x01),  # 88
    ("BIT_OR_TWO_LITERALS", 0x03),  # 89
    ("BIT_XOR", 0x00),  # 90
    ("BIT_XOR_RIGHT_LITERAL", 0x01),  # 91
    ("BIT_XOR_TWO_LITERALS", 0x03),  # 92
    ("BIT_AND", 0x00),  # 93
    ("BIT_AND_RIGHT_LITERAL", 0x01),  # 94
    ("BIT_AND_TWO_LITERALS", 0x03),  # 95
    ("EQUAL", 0x00),  # 96
    ("EQUAL_RIGHT_LITERAL", 0x01),  # 97
    ("EQUAL_TWO_LITERALS", 0x03),  # 98
    ("NOT_EQUAL", 0x00),  # 99
    ("NOT_EQUAL_RIGHT_LITERAL", 0x01),  # 100
    ("NOT_EQUAL_TWO_LITERALS", 0x03),  # 101
    ("STRICT_EQUAL", 0x00),  # 102
    ("STRICT_EQUAL_RIGHT_LITERAL", 0x01),  # 103
    ("STRICT_EQUAL_TWO_LITERALS", 0x03),  # 104
    ("STRICT_NOT_EQUAL", 0x00),  # 105
    ("STRICT_NOT_EQUAL_RIGHT_LITERAL", 0x01),  # 106
    ("STRICT_NOT_EQUAL_TWO_LITERALS", 0x03),  # 107
    ("LESS", 0x00),  # 108
    ("LESS_RIGHT_LITERAL", 0x01),  # 109
    ("LESS_TWO_LITERALS", 0x03),  # 110
    ("GREATER", 0x00),  # 111
    ("GREATER_RIGHT_LITERAL", 0x01),  # 112
    ("GREATER_TWO_LITERALS", 0x03),  # 113
    ("LESS_EQUAL", 0x00),  # 114
    ("LESS_EQUAL_RIGHT_LITERAL", 0x01),  # 115
    ("LESS_EQUAL_TWO_LITERALS", 0x03),  # 116
    ("GREATER_EQUAL", 0x00),  # 117
    ("GREATER_EQUAL_RIGHT_LITERAL", 0x01),  # 118
    ("GREATER_EQUAL_TWO_LITERALS", 0x03),  # 119
    ("IN", 0x00),  # 120
    ("IN_RIGHT_LITERAL", 0x01),  # 121
    ("IN_TWO_LITERALS", 0x03),  # 122
    ("INSTANCEOF", 0x00),  # 123
    ("INSTANCEOF_RIGHT_LITERAL", 0x01),  # 124
    ("INSTANCEOF_TWO_LITERALS", 0x03),  # 125
    ("LEFT_SHIFT", 0x00),  # 126
    ("LEFT_SHIFT_RIGHT_LITERAL", 0x01),  # 127
    ("LEFT_SHIFT_TWO_LITERALS", 0x03),  # 128
    ("RIGHT_SHIFT", 0x00),  # 129
    ("RIGHT_SHIFT_RIGHT_LITERAL", 0x01),  # 130
    ("RIGHT_SHIFT_TWO_LITERALS", 0x03),  # 131
    ("UNS_RIGHT_SHIFT", 0x00),  # 132
    ("UNS_RIGHT_SHIFT_RIGHT_LITERAL", 0x01),  # 133
    ("UNS_RIGHT_SHIFT_TWO_LITERALS", 0x03),  # 134
    ("ADD", 0x00),  # 135
    ("ADD_RIGHT_LITERAL", 0x01),  # 136
    ("ADD_TWO_LITERALS", 0x03),  # 137
    ("SUBTRACT", 0x00),  # 138
    ("SUBTRACT_RIGHT_LITERAL", 0x01),  # 139
    ("SUBTRACT_TWO_LITERALS", 0x03),  # 140
    ("MULTIPLY", 0x00),  # 141
    ("MULTIPLY_RIGHT_LITERAL", 0x01),  # 142
    ("MULTIPLY_TWO_LITERALS", 0x03),  # 143
    ("DIVIDE", 0x00),  # 144
    ("DIVIDE_RIGHT_LITERAL", 0x01),  # 145
    ("DIVIDE_TWO_LITERALS", 0x03),  # 146
    ("MODULO", 0x00),  # 147
    ("MODULO_RIGHT_LITERAL", 0x01),  # 148
    ("MODULO_TWO_LITERALS", 0x03),  # 149
    ("DELETE_PUSH_RESULT", 0x00),  # 150
    ("DELETE_IDENT_PUSH_RESULT", 0x01),  # 151
    ("PRE_INCR", 0x00),  # 152
    ("PRE_INCR_PUSH_RESULT", 0x00),  # 153
    ("PRE_INCR_BLOCK", 0x00),  # 154
    ("PRE_INCR_IDENT", 0x01),  # 155
    ("PRE_INCR_IDENT_PUSH_RESULT", 0x01),  # 156
    ("PRE_INCR_IDENT_BLOCK", 0x01),  # 157
    ("PRE_DECR", 0x00),  # 158
    ("PRE_DECR_PUSH_RESULT", 0x00),  # 159
    ("PRE_DECR_BLOCK", 0x00),  # 160
    ("PRE_DECR_IDENT", 0x01),  # 161
    ("PRE_DECR_IDENT_PUSH_RESULT", 0x01),  # 162
    ("PRE_DECR_IDENT_BLOCK", 0x01),  # 163
    ("POST_INCR", 0x00),  # 164
    ("POST_INCR_PUSH_RESULT", 0x00),  # 165
    ("POST_INCR_BLOCK", 0x00),  # 166
    ("POST_INCR_IDENT", 0x01),  # 167
    ("POST_INCR_IDENT_PUSH_RESULT", 0x01),  # 168
    ("POST_INCR_IDENT_BLOCK", 0x01),  # 169
    ("POST_DECR", 0x00),  # 170
    ("POST_DECR_PUSH_RESULT", 0x00),  # 171
    ("POST_DECR_BLOCK", 0x00),  # 172
    ("POST_DECR_IDENT", 0x01),  # 173
    ("POST_DECR_IDENT_PUSH_RESULT", 0x01),  # 174
    ("POST_DECR_IDENT_BLOCK", 0x01),  # 175
    ("CALL", 0x14),  # 176
    ("CALL_PUSH_RESULT", 0x14),  # 177
    ("CALL_BLOCK", 0x14),  # 178
    ("CALL_PROP", 0x14),  # 179
    ("CALL_PROP_PUSH_RESULT", 0x14),  # 180
    ("CALL_PROP_BLOCK", 0x14),  # 181
    ("CALL0", 0x00),  # 182
    ("CALL0_PUSH_RESULT", 0x00),  # 183
    ("CALL0_BLOCK", 0x00),  # 184
    ("CALL0_PROP", 0x00),  # 185
    ("CALL0_PROP_PUSH_RESULT", 0x00),  # 186
    ("CALL0_PROP_BLOCK", 0x00),  # 187
    ("CALL1", 0x00),  # 188
    ("CALL1_PUSH_RESULT", 0x00),  # 189
    ("CALL1_BLOCK", 0x00),  # 190
    ("CALL1_PROP", 0x00),  # 191
    ("CALL1_PROP_PUSH_RESULT", 0x00),  # 192
    ("CALL1_PROP_BLOCK", 0x00),  # 193
    ("CALL2", 0x00),  # 194
    ("CALL2_PUSH_RESULT", 0x00),  # 195
    ("CALL2_BLOCK", 0x00),  # 196
    ("CALL2_PROP", 0x00),  # 197
    ("CALL2_PROP_PUSH_RESULT", 0x00),  # 198
    ("CALL2_PROP_BLOCK", 0x00),  # 199
    ("ASSIGN", 0x00),  # 200
    ("ASSIGN_PUSH_RESULT", 0x00),  # 201
    ("ASSIGN_BLOCK", 0x00),  # 202
    ("ASSIGN_SET_IDENT", 0x01),  # 203
    ("ASSIGN_SET_IDENT_PUSH_RESULT", 0x01),  # 204
    ("ASSIGN_SET_IDENT_BLOCK", 0x01),  # 205
    ("ASSIGN_LITERAL_SET_IDENT", 0x03),  # 206
    ("ASSIGN_LITERAL_SET_IDENT_PUSH_RESULT", 0x03),  # 207
    ("ASSIGN_LITERAL_SET_IDENT_BLOCK", 0x03),  # 208
    ("ASSIGN_PROP_LITERAL", 0x01),  # 209
    ("ASSIGN_PROP_LITERAL_PUSH_RESULT", 0x01),  # 210
    ("ASSIGN_PROP_LITERAL_BLOCK", 0x01),  # 211
    ("ASSIGN_PROP_THIS_LITERAL", 0x01),  # 212
    ("ASSIGN_PROP_THIS_LITERAL_PUSH_RESULT", 0x01),  # 213
    ("ASSIGN_PROP_THIS_LITERAL_BLOCK", 0x01),  # 214
    ("ASSIGN_ADD", 0x00),  # 215
    ("ASSIGN_ADD_LITERAL", 0x01),  # 216
    ("ASSIGN_SUBTRACT", 0x00),  # 217
    ("ASSIGN_SUBTRACT_LITERAL", 0x01),  # 218
    ("ASSIGN_MULTIPLY", 0x00),  # 219
    ("ASSIGN_MULTIPLY_LITERAL", 0x01),  # 220
    ("ASSIGN_DIVIDE", 0x00),  # 221
    ("ASSIGN_DIVIDE_LITERAL", 0x01),  # 222
    ("ASSIGN_MODULO", 0x00),  # 223
    ("ASSIGN_MODULO_LITERAL", 0x01),  # 224
    ("ASSIGN_LEFT_SHIFT", 0x00),  # 225
    ("ASSIGN_LEFT_SHIFT_LITERAL", 0x01),  # 226
    ("ASSIGN_RIGHT_SHIFT", 0x00),  # 227
    ("ASSIGN_RIGHT_SHIFT_LITERAL", 0x01),  # 228
    ("ASSIGN_UNS_RIGHT_SHIFT", 0x00),  # 229
    ("ASSIGN_UNS_RIGHT_SHIFT_LITERAL", 0x01),  # 230
    ("ASSIGN_BIT_AND", 0x00),  # 231
    ("ASSIGN_BIT_AND_LITERAL", 0x01),  # 232
    ("ASSIGN_BIT_OR", 0x00),  # 233
    ("ASSIGN_BIT_OR_LITERAL", 0x01),  # 234
    ("ASSIGN_BIT_XOR", 0x00),  # 235
    ("ASSIGN_BIT_XOR_LITERAL", 0x01),  # 236
    ("END", 0x00),  # 237
]
CBC_EXT = [
    ("NOP", 0x00),  # 0
    ("WITH_CREATE_CONTEXT", 0x18),  # 1
    ("WITH_CREATE_CONTEXT_2", 0x18),  # 2
    ("WITH_CREATE_CONTEXT_3", 0x18),  # 3
    ("FOR_IN_GET_NEXT", 0x00),  # 4
    ("FOR_IN_CREATE_CONTEXT", 0x18),  # 5
    ("FOR_IN_CREATE_CONTEXT_2", 0x18),  # 6
    ("FOR_IN_CREATE_CONTEXT_3", 0x18),  # 7
    ("SET_GETTER", 0x03),  # 8
    ("BRANCH_IF_FOR_IN_HAS_NEXT", 0x08),  # 9
    ("BRANCH_IF_FOR_IN_HAS_NEXT_2", 0x08),  # 10
    ("BRANCH_IF_FOR_IN_HAS_NEXT_3", 0x08),  # 11
    ("SET_SETTER", 0x03),  # 12
    ("TRY_CREATE_CONTEXT", 0x18),  # 13
    ("TRY_CREATE_CONTEXT_2", 0x18),  # 14
    ("TRY_CREATE_CONTEXT_3", 0x18),  # 15
    ("THROW_REFERENCE_ERROR", 0x00),  # 16
    ("CATCH", 0x18),  # 17
    ("CATCH_2", 0x18),  # 18
    ("CATCH_3", 0x18),  # 19
    ("PUSH_UNDEFINED_BASE", 0x00),  # 20
    ("FINALLY", 0x18),  # 21
    ("FINALLY_2", 0x18),  # 22
    ("FINALLY_3", 0x18),  # 23
    ("PUSH_LITERAL_PUSH_NUMBER_0", 0x01),  # 24
    ("PUSH_LITERAL_PUSH_NUMBER_POS_BYTE", 0x05),  # 25
    ("PUSH_LITERAL_PUSH_NUMBER_NEG_BYTE", 0x05),  # 26
    ("RESOURCE_NAME", 0x00),  # 27
    ("LINE", 0x00),  # 28
    ("SET_COMPUTED_PROPERTY", 0x00),  # 29
    ("SET_COMPUTED_PROPERTY_LITERAL", 0x01),  # 30
    ("SET_COMPUTED_GETTER", 0x01),  # 31
    ("SET_COMPUTED_SETTER", 0x01),  # 32
    ("SET_STATIC_PROPERTY_LITERAL", 0x03),  # 33
    ("SET_STATIC_COMPUTED_PROPERTY_LITERAL", 0x01),  # 34
    ("SET_STATIC_GETTER", 0x03),  # 35
    ("SET_STATIC_SETTER", 0x03),  # 36
    ("SET_STATIC_COMPUTED_GETTER", 0x01),  # 37
    ("SET_STATIC_COMPUTED_SETTER", 0x01),  # 38
    ("ASSIGN_ADD_PUSH_RESULT", 0x00),  # 39
    ("ASSIGN_ADD_LITERAL_PUSH_RESULT", 0x01),  # 40
    ("ASSIGN_SUBTRACT_PUSH_RESULT", 0x00),  # 41
    ("ASSIGN_SUBTRACT_LITERAL_PUSH_RESULT", 0x01),  # 42
    ("ASSIGN_MULTIPLY_PUSH_RESULT", 0x00),  # 43
    ("ASSIGN_MULTIPLY_LITERAL_PUSH_RESULT", 0x01),  # 44
    ("ASSIGN_DIVIDE_PUSH_RESULT", 0x00),  # 45
    ("ASSIGN_DIVIDE_LITERAL_PUSH_RESULT", 0x01),  # 46
    ("ASSIGN_MODULO_PUSH_RESULT", 0x00),  # 47
    ("ASSIGN_MODULO_LITERAL_PUSH_RESULT", 0x01),  # 48
    ("ASSIGN_LEFT_SHIFT_PUSH_RESULT", 0x00),  # 49
    ("ASSIGN_LEFT_SHIFT_LITERAL_PUSH_RESULT", 0x01),  # 50
    ("ASSIGN_RIGHT_SHIFT_PUSH_RESULT", 0x00),  # 51
    ("ASSIGN_RIGHT_SHIFT_LITERAL_PUSH_RESULT", 0x01),  # 52
    ("ASSIGN_UNS_RIGHT_SHIFT_PUSH_RESULT", 0x00),  # 53
    ("ASSIGN_UNS_RIGHT_SHIFT_LITERAL_PUSH_RESULT", 0x01),  # 54
    ("ASSIGN_BIT_AND_PUSH_RESULT", 0x00),  # 55
    ("ASSIGN_BIT_AND_LITERAL_PUSH_RESULT", 0x01),  # 56
    ("ASSIGN_BIT_OR_PUSH_RESULT", 0x00),  # 57
    ("ASSIGN_BIT_OR_LITERAL_PUSH_RESULT", 0x01),  # 58
    ("ASSIGN_BIT_XOR_PUSH_RESULT", 0x00),  # 59
    ("ASSIGN_BIT_XOR_LITERAL_PUSH_RESULT", 0x01),  # 60
    ("ASSIGN_ADD_BLOCK", 0x00),  # 61
    ("ASSIGN_ADD_LITERAL_BLOCK", 0x01),  # 62
    ("ASSIGN_SUBTRACT_BLOCK", 0x00),  # 63
    ("ASSIGN_SUBTRACT_LITERAL_BLOCK", 0x01),  # 64
    ("ASSIGN_MULTIPLY_BLOCK", 0x00),  # 65
    ("ASSIGN_MULTIPLY_LITERAL_BLOCK", 0x01),  # 66
    ("ASSIGN_DIVIDE_BLOCK", 0x00),  # 67
    ("ASSIGN_DIVIDE_LITERAL_BLOCK", 0x01),  # 68
    ("ASSIGN_MODULO_BLOCK", 0x00),  # 69
    ("ASSIGN_MODULO_LITERAL_BLOCK", 0x01),  # 70
    ("ASSIGN_LEFT_SHIFT_BLOCK", 0x00),  # 71
    ("ASSIGN_LEFT_SHIFT_LITERAL_BLOCK", 0x01),  # 72
    ("ASSIGN_RIGHT_SHIFT_BLOCK", 0x00),  # 73
    ("ASSIGN_RIGHT_SHIFT_LITERAL_BLOCK", 0x01),  # 74
    ("ASSIGN_UNS_RIGHT_SHIFT_BLOCK", 0x00),  # 75
    ("ASSIGN_UNS_RIGHT_SHIFT_LITERAL_BLOCK", 0x01),  # 76
    ("ASSIGN_BIT_AND_BLOCK", 0x00),  # 77
    ("ASSIGN_BIT_AND_LITERAL_BLOCK", 0x01),  # 78
    ("ASSIGN_BIT_OR_BLOCK", 0x00),  # 79
    ("ASSIGN_BIT_OR_LITERAL_BLOCK", 0x01),  # 80
    ("ASSIGN_BIT_XOR_BLOCK", 0x00),  # 81
    ("ASSIGN_BIT_XOR_LITERAL_BLOCK", 0x01),  # 82
    ("END", 0x00),  # 83
]


LIT1, LIT2, BYTE, BRANCH, FWD = 0x01, 0x02, 0x04, 0x08, 0x10
SIMPLE = {0: 'empty', 1: 'error', 2: 'false', 3: 'true', 4: 'undefined', 5: 'null', 6: 'hole', 7: 'not_found', 8: 'regref'}
F_FUNCTION, F_FULL_LIT, F_U16, F_STRICT, F_ARGS_NEEDED = 1, 2, 4, 8, 16
SFLAG_NAMES = ['function', 'full_lit_enc', 'uint16_args', 'strict', 'arguments_needed', 'no_lex_env', 'arrow',
               'static', 'debugger_ignore', 'constructor']


class Snap:
    def __init__(self, data, numsize=None):
        self.d = data
        (self.magic, self.version, self.flags, self.lit_off, self.nfuncs) = struct.unpack_from('<5I', data, 0)
        if self.magic != 0x5952524A:
            raise ValueError('not a JerryScript snapshot (magic %08x)' % self.magic)
        self.funcs = list(struct.unpack_from('<%dI' % self.nfuncs, data, 20))
        self.numrefs = set()
        self.strrefs = set()
        self.numsize = numsize
        self._scan_refs()
        if self.numsize is None:
            self.numsize = self._infer_numsize()

    # ---- literal table -------------------------------------------------
    def _scan_refs(self):
        seen = set()
        for fo in self.funcs:
            self._scan_func(fo & ~1, seen)

    def _func_layout(self, a):
        d = self.d
        size, refs, sf = struct.unpack_from('<3H', d, a)
        f = {'addr': a, 'size': size << 3, 'refs': refs, 'sflags': sf}
        if not sf & F_FUNCTION:
            f['regex'] = d[a + 6:a + 6 + refs]
            return f
        if sf & F_U16:
            (f['stack_limit'], f['argument_end'], f['register_end'], f['ident_end'], f['const_literal_end'],
             f['literal_end'], _pad) = struct.unpack_from('<7H', d, a + 6)
            hs = 20
        else:
            (f['stack_limit'], f['argument_end'], f['register_end'], f['ident_end'], f['const_literal_end'],
             f['literal_end']) = struct.unpack_from('<6B', d, a + 6)
            hs = 12
        nl = f['literal_end'] - f['register_end']
        f['lits'] = list(struct.unpack_from('<%dI' % nl, d, a + hs))
        f['code_start'] = a + hs + 4 * nl
        nargs = f['argument_end'] if (sf & F_ARGS_NEEDED and not sf & F_STRICT) else 0
        f['argnames'] = list(struct.unpack_from('<%dI' % nargs, d, a + f['size'] - 4 * nargs)) if nargs else []
        f['code_end'] = a + f['size'] - 4 * nargs
        return f

    def _note(self, v):
        if (v & 7) == 7:
            (self.numrefs if v & 8 else self.strrefs).add(v >> 4)

    def _scan_func(self, a, seen):
        if a in seen:
            return
        seen.add(a)
        f = self._func_layout(a)
        if 'regex' in f:
            return
        ncl = f['const_literal_end'] - f['register_end']
        for v in f['lits'][:ncl] + f['argnames']:
            self._note(v)
        for v in f['lits'][ncl:]:
            if v:
                self._scan_func(a + v, seen)

    def _infer_numsize(self):
        """Width of number literals = gap to the next literal (strings are dense, 2-byte aligned)."""
        offs = sorted(self.numrefs | self.strrefs)
        end = len(self.d) - self.lit_off
        gaps = set()
        for i, o in enumerate(offs):
            if o in self.numrefs:
                nxt = offs[i + 1] if i + 1 < len(offs) else end
                gaps.add(nxt - o)
        if not gaps:
            return 8
        return min(gaps) if min(gaps) in (4, 8) else 8

    def string_at(self, off):
        p = self.lit_off + off
        n = struct.unpack_from('<H', self.d, p)[0]
        return self.d[p + 2:p + 2 + n].decode('utf-8', 'replace')

    def number_at(self, off):
        p = self.lit_off + off
        return struct.unpack_from('<f' if self.numsize == 4 else '<d', self.d, p)[0]

    def literal_table(self):
        """Walk every entry referenced by byte code; returns [(off, kind, value)]."""
        out = []
        for o in sorted(self.numrefs | self.strrefs):
            if o in self.numrefs:
                out.append((o, 'num', self.number_at(o)))
            else:
                out.append((o, 'str', self.string_at(o)))
        return out

    def value(self, v):
        if (v & 7) == 7:
            return repr(self.number_at(v >> 4)) if v & 8 else repr(self.string_at(v >> 4))
        if (v & 0xF) == 0:
            iv = v >> 4
            if iv & 0x8000000:
                iv -= 0x10000000
            return 'int:%d' % iv
        if (v & 0xF) == 8:
            return SIMPLE.get(v >> 4, 'simple:%d' % (v >> 4))
        return 'raw:0x%08x' % v

    # ---- disassembly -----------------------------------------------------
    def lit_name(self, f, idx):
        if idx < f['register_end']:
            return 'r%d' % idx
        if idx < f['literal_end']:
            v = f['lits'][idx - f['register_end']]
            if idx < f['const_literal_end']:
                kind = 'id' if idx < f['ident_end'] else 'lit'
                return '%s:%s' % (kind, self.value(v))
            return 'func@0x%x' % (f['addr'] + v) if v else 'func@self'
        return 'lit#%d' % idx

    def disasm_func(self, a, out, seen, depth=0):
        if a in seen:
            return
        seen.add(a)
        f = self._func_layout(a)
        ind = '  ' * depth
        if 'regex' in f:
            out.append('%s== regex @0x%x flags=0x%x /%s/' % (ind, a, f['sflags'], f['regex'].decode('utf-8', 'replace')))
            return
        names = [n for i, n in enumerate(SFLAG_NAMES) if f['sflags'] >> i & 1]
        out.append('%s== function @0x%x size=%d flags=[%s] stack=%d args=%d regs=%d ident_end=%d const_end=%d lit_end=%d'
                   % (ind, a, f['size'], ','.join(names), f['stack_limit'], f['argument_end'], f['register_end'],
                      f['ident_end'], f['const_literal_end'], f['literal_end']))
        if f['argnames']:
            out.append('%s   argnames: %s' % (ind, ', '.join(self.value(v) for v in f['argnames'])))
        for i, v in enumerate(f['lits']):
            idx = i + f['register_end']
            out.append('%s   [%d] %s' % (ind, idx, self.lit_name(f, idx)))
        limit, delta = (128, 0x8000) if f['sflags'] & F_FULL_LIT else (255, 0xFE01)
        d = self.d
        p = f['code_start']
        end = f['code_end']
        children = []

        def rd_lit():
            nonlocal p
            x = d[p]
            p += 1
            if x >= limit:
                x = ((x << 8) | d[p]) - delta
                p += 1
            return x & 0xFFFF

        while p < end:
            if all(b == 0 for b in d[p:end]) and end - p < 8:
                break
            start = p
            op = d[p]
            p += 1
            ext = op == 0
            if ext:
                op = d[p]
                p += 1
                name, fl = CBC_EXT[op] if op < len(CBC_EXT) else ('EXT_%d?' % op, 0)
                name = 'EXT_' + name
            else:
                name, fl = CBC[op] if op < len(CBC) else ('OP_%d?' % op, 0)
            args = []
            if not ext and name == 'INITIALIZE_VARS':
                lo, hi = rd_lit(), rd_lit()
                for i in range(lo, hi + 1):
                    args.append('%s=%s' % (self.lit_name(f, i), self.lit_name(f, rd_lit())))
            elif ext and name == 'EXT_LINE':
                v = 0
                while True:
                    b = d[p]
                    p += 1
                    v = (v << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                args.append('line:%d' % v)
            else:
                if fl & (LIT1 | LIT2):
                    args.append(self.lit_name(f, rd_lit()))
                if fl & LIT2:
                    args.append(self.lit_name(f, rd_lit()))
                    if not fl & LIT1:
                        args.append(self.lit_name(f, rd_lit()))
                if fl & BYTE:
                    b = d[p]
                    p += 1
                    if name.endswith('PUSH_NUMBER_POS_BYTE'):
                        args.append('num:%d' % (b + 1))
                    elif name.endswith('PUSH_NUMBER_NEG_BYTE'):
                        args.append('num:%d' % -(b + 1))
                    else:
                        args.append('byte:%d' % b)
                if fl & BRANCH:
                    n = op & 3
                    off = 0
                    for _ in range(n):
                        off = (off << 8) | d[p]
                        p += 1
                    rel = start - f['code_start']
                    args.append('->%d' % (rel + off if fl & FWD else rel - off))
            for a2 in args:
                if a2.startswith('func@0x'):
                    children.append(int(a2[7:], 16))
            out.append('%s  %4d: %-28s %s' % (ind, start - f['code_start'], name, ' '.join(args)))
        ncl = f['const_literal_end'] - f['register_end']
        for v in f['lits'][ncl:]:
            if v:
                self.disasm_func(a + v, out, seen, depth + 1)


def main(argv):
    mode = 'full'
    numsize = None
    files = []
    for a in argv:
        if a == '--lits':
            mode = 'lits'
        elif a == '--header':
            mode = 'header'
        elif a == '--float32':
            numsize = 4
        elif a == '--float64':
            numsize = 8
        elif a in ('-h', '--help'):
            print(__doc__)
            return 0
        else:
            files.append(a)
    if not files:
        print(__doc__)
        return 2
    rc = 0
    for fn in files:
        data = open(fn, 'rb').read()
        try:
            s = Snap(data, numsize)
        except (ValueError, struct.error) as e:
            print('%s: %s' % (fn, e))
            rc = 1
            continue
        fl = []
        if s.flags & 1: fl.append('HAS_REGEX_LITERAL')
        if s.flags & 2: fl.append('HAS_CLASS_LITERAL')
        if s.flags & 0x100: fl.append('FOUR_BYTE_CPOINTER')
        print('%s: JRRY v%d flags=0x%x [%s] lit_table=0x%x funcs=%s size=%d num_literals=%d (float%d)'
              % (fn, s.version, s.flags, '|'.join(fl), s.lit_off, [hex(x) for x in s.funcs], len(data),
                 len(s.numrefs), s.numsize * 8))
        if mode == 'header':
            continue
        if mode == 'lits':
            for o, k, v in s.literal_table():
                print('  +0x%04x %s %r' % (o, k, v))
            continue
        out = []
        seen = set()
        for fo in s.funcs:
            s.disasm_func(fo & ~1, out, seen)
        print('\n'.join(out))
        print('-- literal table')
        for o, k, v in s.literal_table():
            print('  +0x%04x %s %r' % (o, k, v))
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
