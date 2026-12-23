#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <datetime.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "blood_toml_core.h"

/* ---------------- Per-thread runtime & scratch state ---------------- */

typedef struct {
    PyObject **stack;
    size_t stack_len;
    size_t stack_cap;
    PyObject *result_str;
    int has_error;
    uint8_t err_kind; /* 0=Parse, 1=NotFound, 2=Conflict */
    char err_msg[512];
    uint64_t err_line;
    uint64_t err_col;
    uint64_t err_off;
    int entered;
} ThreadState;

static pthread_key_t g_ts_key;
static pthread_once_t g_ts_once = PTHREAD_ONCE_INIT;
static _Thread_local ThreadState *t_ts_cache = NULL;

static void ts_destructor(void *ptr) {
    ThreadState *st = (ThreadState *)ptr;
    if (!st) return;
    /* stack_len is unwound to 0 and result_str is cleared before every
       C entry point returns; never touch Python refcounts here because
       the OS thread may be exiting without holding the GIL. */
    free(st->stack);
    st->stack = NULL;
    if (st->entered) {
        blood_thread_leave();
        st->entered = 0;
    }
    free(st);
}

static void ts_init_key(void) {
    pthread_key_create(&g_ts_key, ts_destructor);
}

static ThreadState *ensure_thread_state(void) {
    ThreadState *st = t_ts_cache;
    if (!st) {
        pthread_once(&g_ts_once, ts_init_key);
        st = (ThreadState *)pthread_getspecific(g_ts_key);
        if (!st) {
            st = (ThreadState *)calloc(1, sizeof(ThreadState));
            if (!st) {
                PyErr_NoMemory();
                return NULL;
            }
            if (pthread_setspecific(g_ts_key, st) != 0) {
                free(st);
                PyErr_SetString(PyExc_RuntimeError, "Failed to register thread-local state");
                return NULL;
            }
        }
        t_ts_cache = st;
    }
    if (!st->entered) {
        if (blood_thread_enter() != 0) {
            PyErr_SetString(PyExc_RuntimeError, "Failed to initialize Blood runtime thread state");
            return NULL;
        }
        st->entered = 1;
    }
    return st;
}

static inline ThreadState *cur_ts(void) {
    return t_ts_cache;
}

static int ensure_stack(ThreadState *st, size_t need) {
    if (need <= st->stack_cap) return 0;
    size_t ncap = st->stack_cap ? st->stack_cap * 2 : 2048;
    while (ncap < need) ncap *= 2;
    PyObject **nstack = (PyObject **)realloc(st->stack, ncap * sizeof(PyObject *));
    if (!nstack) {
        PyErr_NoMemory();
        return -1;
    }
    st->stack = nstack;
    st->stack_cap = ncap;
    return 0;
}

/* ---------------- Module-scoped immutable / GIL-guarded state ---------------- */

static PyObject *g_tz_utc = NULL;
static PyObject *g_decode_error = NULL;

/* Direct-mapped ASCII key cache (4096 entries).
   Safe under the GIL on standard builds; disabled under free-threaded builds. */
#ifndef Py_GIL_DISABLED

#define KEY_CACHE_SIZE 4096
#define KEY_CACHE_MASK (KEY_CACHE_SIZE - 1)
#define KEY_CACHE_MAX_LEN 64

typedef struct {
    PyObject *obj;
    uint32_t len;
    uint64_t sig;
    char data[KEY_CACHE_MAX_LEN];
} KeyCacheEntry;

static KeyCacheEntry g_key_cache[KEY_CACHE_SIZE];

static inline uint64_t hash_key_bytes(const uint8_t *p, size_t len) {
    uint64_t h = 14695981039346656037ULL ^ (uint64_t)len;
    if (len >= 8) {
        uint64_t a, b;
        memcpy(&a, p, 8);
        memcpy(&b, p + len - 8, 8);
        h ^= a * 0x9e3779b97f4a7c15ULL;
        h = (h << 27) | (h >> 37);
        h ^= b;
        h *= 0xbf58476d1ce4e5b9ULL;
        return h ^ (h >> 31);
    }
    for (size_t i = 0; i < len; i++) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static void clear_key_cache(void) {
    for (size_t i = 0; i < KEY_CACHE_SIZE; i++) {
        Py_CLEAR(g_key_cache[i].obj);
        g_key_cache[i].len = 0;
        g_key_cache[i].sig = 0;
    }
}

#endif /* !Py_GIL_DISABLED */

static inline int is_all_ascii(const uint8_t *p, size_t len) {
    size_t i = 0;
    while (i + 8 <= len) {
        uint64_t w;
        memcpy(&w, p + i, 8);
        if (w & 0x8080808080808080ULL) return 0;
        i += 8;
    }
    while (i < len) {
        if (p[i] & 0x80u) return 0;
        i++;
    }
    return 1;
}

static inline PyObject *make_str_fast(const uint8_t *p, size_t len) {
    if (len == 0) {
        return PyUnicode_New(0, 127);
    }
    if (is_all_ascii(p, len)) {
        PyObject *s = PyUnicode_New((Py_ssize_t)len, 127);
        if (!s) return NULL;
        memcpy(PyUnicode_1BYTE_DATA(s), p, len);
        return s;
    }
    return PyUnicode_FromStringAndSize((const char *)p, (Py_ssize_t)len);
}

static inline PyObject *get_cached_key(const uint8_t *p, size_t len, int *is_borrowed) {
#ifndef Py_GIL_DISABLED
    if (len > 0 && len <= KEY_CACHE_MAX_LEN && is_all_ascii(p, len)) {
        uint64_t sig = hash_key_bytes(p, len);
        KeyCacheEntry *e = &g_key_cache[sig & KEY_CACHE_MASK];
        if (e->obj && e->sig == sig && e->len == (uint32_t)len && memcmp(e->data, p, len) == 0) {
            *is_borrowed = 1;
            return e->obj;
        }
        PyObject *s = PyUnicode_New((Py_ssize_t)len, 127);
        if (!s) return NULL;
        memcpy(PyUnicode_1BYTE_DATA(s), p, len);
        if (e->obj) Py_DECREF(e->obj);
        e->obj = s;
        e->sig = sig;
        e->len = (uint32_t)len;
        memcpy(e->data, p, len);
        *is_borrowed = 1;
        return s;
    }
#endif
    *is_borrowed = 0;
    return make_str_fast(p, len);
}

/* ---------------- Fast RFC 3339 / TOML 1.1 datetime parser ---------------- */

static inline int parse_2d(const uint8_t *p) {
    return (p[0] - '0') * 10 + (p[1] - '0');
}

static inline int parse_4d(const uint8_t *p) {
    return (p[0] - '0') * 1000 + (p[1] - '0') * 100 + (p[2] - '0') * 10 + (p[3] - '0');
}

/* Parses HH:MM[:SS][.fraction] starting at p[pos], returning new pos. */
static size_t parse_time_part(
    const uint8_t *p, size_t len, size_t pos,
    int *hour, int *minute, int *second, int *usec
) {
    *hour = parse_2d(p + pos); pos += 2;
    pos++; /* ':' */
    *minute = parse_2d(p + pos); pos += 2;
    *second = 0;
    *usec = 0;
    if (pos < len && p[pos] == ':') {
        pos++;
        *second = parse_2d(p + pos); pos += 2;
        if (*second == 60) *second = 59;
        if (pos < len && p[pos] == '.') {
            pos++;
            int scale = 100000;
            int us = 0;
            while (pos < len && p[pos] >= '0' && p[pos] <= '9') {
                if (scale > 0) {
                    us += (p[pos] - '0') * scale;
                    scale /= 10;
                }
                pos++;
            }
            *usec = us;
        }
    }
    return pos;
}

static PyObject *make_datetime_obj(const uint8_t *p, size_t len, uint8_t kind) {
    if (kind == 2) {
        /* LocalDate: YYYY-MM-DD */
        int year = parse_4d(p);
        int month = parse_2d(p + 5);
        int day = parse_2d(p + 8);
        return PyDate_FromDate(year, month, day);
    }
    if (kind == 3) {
        /* LocalTime: HH:MM[:SS][.frac] */
        int hour = 0, minute = 0, second = 0, usec = 0;
        parse_time_part(p, len, 0, &hour, &minute, &second, &usec);
        return PyTime_FromTime(hour, minute, second, usec);
    }
    /* DateTime: YYYY-MM-DD[Tt ]HH:MM[:SS][.frac][Z|z|(+|-)HH:MM] */
    int year = parse_4d(p);
    int month = parse_2d(p + 5);
    int day = parse_2d(p + 8);
    int hour = 0, minute = 0, second = 0, usec = 0;
    size_t pos = parse_time_part(p, len, 11, &hour, &minute, &second, &usec);
    if (kind == 1 || pos >= len) {
        return PyDateTime_FromDateAndTime(year, month, day, hour, minute, second, usec);
    }
    uint8_t tz_c = p[pos];
    if (tz_c == 'Z' || tz_c == 'z') {
        PyObject *tz = g_tz_utc ? g_tz_utc : PyDateTime_TimeZone_UTC;
        return PyDateTimeAPI->DateTime_FromDateAndTime(
            year, month, day, hour, minute, second, usec, tz, PyDateTimeAPI->DateTimeType
        );
    }
    int sign = (tz_c == '-') ? -1 : 1;
    int tz_h = parse_2d(p + pos + 1);
    int tz_m = parse_2d(p + pos + 4);
    int total_sec = sign * (tz_h * 3600 + tz_m * 60);
    if (total_sec == 0) {
        PyObject *tz = g_tz_utc ? g_tz_utc : PyDateTime_TimeZone_UTC;
        return PyDateTimeAPI->DateTime_FromDateAndTime(
            year, month, day, hour, minute, second, usec, tz, PyDateTimeAPI->DateTimeType
        );
    }
    PyObject *delta = PyDelta_FromDSU(0, total_sec, 0);
    if (!delta) return NULL;
    PyObject *tz = PyTimeZone_FromOffset(delta);
    Py_DECREF(delta);
    if (!tz) return NULL;
    PyObject *dt = PyDateTimeAPI->DateTime_FromDateAndTime(
        year, month, day, hour, minute, second, usec, tz, PyDateTimeAPI->DateTimeType
    );
    Py_DECREF(tz);
    return dt;
}

/* ---------------- Callbacks invoked by Blood (PyBridge) ---------------- */

uint64_t bt_bool(uint8_t v) {
    PyObject *o = v ? Py_True : Py_False;
    Py_INCREF(o);
    return (uint64_t)(uintptr_t)o;
}

uint64_t bt_int_i64(int64_t v) {
    return (uint64_t)(uintptr_t)PyLong_FromLongLong((long long)v);
}

uint64_t bt_float(double v) {
    return (uint64_t)(uintptr_t)PyFloat_FromDouble(v);
}

uint64_t bt_str(const uint8_t *p, size_t len) {
    return (uint64_t)(uintptr_t)make_str_fast(p, len);
}

uint64_t bt_datetime(const uint8_t *p, size_t len, uint8_t kind) {
    return (uint64_t)(uintptr_t)make_datetime_obj(p, len, kind);
}

uint64_t bt_dict_new(void) {
    return (uint64_t)(uintptr_t)PyDict_New();
}

static inline int32_t dict_set_owned(PyObject *dict, const uint8_t *kp, size_t klen, PyObject *val) {
    if (!val) return -1;
    int borrowed = 0;
    PyObject *key = get_cached_key(kp, klen, &borrowed);
    if (!key) {
        Py_DECREF(val);
        return -1;
    }
    int r = PyDict_SetItem(dict, key, val);
    if (!borrowed) Py_DECREF(key);
    Py_DECREF(val);
    return (r == 0) ? 0 : -1;
}

int32_t bt_dict_set(uint64_t dict_u, const uint8_t *kp, size_t klen, uint64_t val_u) {
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, (PyObject *)(uintptr_t)val_u);
}

int32_t bt_dict_set_int(uint64_t dict_u, const uint8_t *kp, size_t klen, int64_t v) {
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, PyLong_FromLongLong((long long)v));
}

int32_t bt_dict_set_float(uint64_t dict_u, const uint8_t *kp, size_t klen, double v) {
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, PyFloat_FromDouble(v));
}

int32_t bt_dict_set_bool(uint64_t dict_u, const uint8_t *kp, size_t klen, uint8_t v) {
    PyObject *o = v ? Py_True : Py_False;
    Py_INCREF(o);
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, o);
}

int32_t bt_dict_set_str(uint64_t dict_u, const uint8_t *kp, size_t klen, const uint8_t *vp, size_t vlen) {
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, make_str_fast(vp, vlen));
}

int32_t bt_dict_set_dt(uint64_t dict_u, const uint8_t *kp, size_t klen, const uint8_t *rp, size_t rlen, uint8_t kind) {
    return dict_set_owned((PyObject *)(uintptr_t)dict_u, kp, klen, make_datetime_obj(rp, rlen, kind));
}

uint64_t bt_stack_mark(void) {
    return (uint64_t)cur_ts()->stack_len;
}

static inline int32_t stack_push_owned(PyObject *o) {
    if (!o) return -1;
    ThreadState *st = cur_ts();
    if (ensure_stack(st, st->stack_len + 1) != 0) {
        Py_DECREF(o);
        return -1;
    }
    st->stack[st->stack_len++] = o;
    return 0;
}

int32_t bt_stack_push(uint64_t val_u) {
    return stack_push_owned((PyObject *)(uintptr_t)val_u);
}

int32_t bt_stack_push_int(int64_t v) {
    return stack_push_owned(PyLong_FromLongLong((long long)v));
}

int32_t bt_stack_push_float(double v) {
    return stack_push_owned(PyFloat_FromDouble(v));
}

int32_t bt_stack_push_bool(uint8_t v) {
    PyObject *o = v ? Py_True : Py_False;
    Py_INCREF(o);
    return stack_push_owned(o);
}

int32_t bt_stack_push_str(const uint8_t *p, size_t len) {
    return stack_push_owned(make_str_fast(p, len));
}

int32_t bt_stack_push_dt(const uint8_t *p, size_t len, uint8_t kind) {
    return stack_push_owned(make_datetime_obj(p, len, kind));
}

uint64_t bt_stack_finish_list(uint64_t mark_u) {
    ThreadState *st = cur_ts();
    size_t mark = (size_t)mark_u;
    size_t count = st->stack_len - mark;
    PyObject *lst = PyList_New((Py_ssize_t)count);
    if (!lst) {
        for (size_t i = mark; i < st->stack_len; i++) Py_DECREF(st->stack[i]);
        st->stack_len = mark;
        return 0;
    }
    for (size_t i = 0; i < count; i++) {
        PyList_SET_ITEM(lst, (Py_ssize_t)i, st->stack[mark + i]);
    }
    st->stack_len = mark;
    return (uint64_t)(uintptr_t)lst;
}

void bt_stack_unwind(uint64_t mark_u) {
    ThreadState *st = cur_ts();
    size_t mark = (size_t)mark_u;
    for (size_t i = mark; i < st->stack_len; i++) {
        Py_DECREF(st->stack[i]);
    }
    st->stack_len = mark;
}

void bt_decref(uint64_t obj_u) {
    PyObject *o = (PyObject *)(uintptr_t)obj_u;
    Py_XDECREF(o);
}

int32_t bt_set_result_str(const uint8_t *p, size_t len) {
    ThreadState *st = cur_ts();
    Py_XDECREF(st->result_str);
    st->result_str = make_str_fast(p, len);
    return st->result_str ? 0 : -1;
}

void bt_set_error(uint8_t kind, const uint8_t *p, size_t len, uint64_t line, uint64_t col, uint64_t offset) {
    ThreadState *st = cur_ts();
    st->has_error = 1;
    st->err_kind = kind;
    st->err_line = line;
    st->err_col = col;
    st->err_off = offset;
    size_t n = (len < sizeof(st->err_msg) - 1) ? len : (sizeof(st->err_msg) - 1);
    if (n > 0) memcpy(st->err_msg, p, n);
    st->err_msg[n] = '\0';
}

/* ---------------- Helpers for Python entry points ---------------- */

static int get_bytes_view(PyObject *obj, const uint8_t **out_ptr, size_t *out_len, Py_buffer *view, int *got_buf) {
    *got_buf = 0;
    if (PyBytes_CheckExact(obj)) {
        *out_ptr = (const uint8_t *)PyBytes_AS_STRING(obj);
        *out_len = (size_t)PyBytes_GET_SIZE(obj);
        return 0;
    }
    if (PyUnicode_Check(obj)) {
        Py_ssize_t sz = 0;
        const char *utf8 = PyUnicode_AsUTF8AndSize(obj, &sz);
        if (!utf8) return -1;
        *out_ptr = (const uint8_t *)utf8;
        *out_len = (size_t)sz;
        return 0;
    }
    if (PyObject_GetBuffer(obj, view, PyBUF_SIMPLE) == 0) {
        *out_ptr = (const uint8_t *)view->buf;
        *out_len = (size_t)view->len;
        *got_buf = 1;
        return 0;
    }
    PyErr_SetString(PyExc_TypeError, "Expected bytes, bytearray, memoryview, or str");
    return -1;
}

static int parse_spec_obj(PyObject *obj, uint8_t *out_spec) {
    if (!obj) { *out_spec = 0; return 0; }
    Py_ssize_t sz = 0;
    const char *s = PyUnicode_AsUTF8AndSize(obj, &sz);
    if (!s) return -1;
    if (sz == 3 && memcmp(s, "1.0", 3) == 0) { *out_spec = 1; return 0; }
    if (sz == 3 && memcmp(s, "1.1", 3) == 0) { *out_spec = 0; return 0; }
    PyErr_Format(PyExc_ValueError, "Unknown TOML spec '%s' (expected '1.0' or '1.1')", s);
    return -1;
}

static void raise_blood_error(ThreadState *st) {
    if (PyErr_Occurred()) return;
    PyObject *decode_err = g_decode_error ? g_decode_error : PyExc_ValueError;
    int32_t trap = blood_last_trap_code();
    if (trap != 0) {
        PyErr_Format(PyExc_RuntimeError, "Blood runtime trap (%d): %s", trap, blood_last_trap_msg());
    } else if (st->has_error) {
        if (st->err_kind == 1) {
            PyErr_Format(PyExc_KeyError, "%s", st->err_msg);
        } else if (st->err_kind == 2) {
            PyErr_Format(decode_err, "%s", st->err_msg);
        } else {
            PyErr_Format(
                decode_err,
                "%s (at line %llu, col %llu, byte %llu)",
                st->err_msg,
                (unsigned long long)st->err_line,
                (unsigned long long)st->err_col,
                (unsigned long long)st->err_off
            );
        }
    } else {
        PyErr_SetString(decode_err, "Invalid TOML");
    }
}

/* ---------------- Python module methods ---------------- */

static PyObject *py_loads(PyObject *self, PyObject *const *args, Py_ssize_t nargs, PyObject *kwnames) {
    (void)self;
    if (nargs != 1) {
        PyErr_SetString(PyExc_TypeError, "loads() takes 1 positional argument (data)");
        return NULL;
    }
    uint8_t spec = 0;
    if (kwnames) {
        Py_ssize_t nkw = PyTuple_GET_SIZE(kwnames);
        for (Py_ssize_t i = 0; i < nkw; i++) {
            const char *kw = PyUnicode_AsUTF8(PyTuple_GET_ITEM(kwnames, i));
            if (!kw) return NULL;
            if (strcmp(kw, "spec") == 0) {
                if (parse_spec_obj(args[nargs + i], &spec) != 0) return NULL;
            } else {
                PyErr_Format(PyExc_TypeError, "Unexpected keyword argument '%s'", kw);
                return NULL;
            }
        }
    }
    const uint8_t *data = NULL;
    size_t len = 0;
    Py_buffer view;
    int got_buf = 0;
    if (get_bytes_view(args[0], &data, &len, &view, &got_buf) != 0) return NULL;

    ThreadState *st = ensure_thread_state();
    if (!st) {
        if (got_buf) PyBuffer_Release(&view);
        return NULL;
    }

    st->has_error = 0;
    uint64_t res_u = blood_toml_loads(data, len, spec);
    if (got_buf) PyBuffer_Release(&view);
    if (res_u == 0) {
        for (size_t i = 0; i < st->stack_len; i++) {
            Py_DECREF(st->stack[i]);
        }
        st->stack_len = 0;
        raise_blood_error(st);
        return NULL;
    }
    return (PyObject *)(uintptr_t)res_u;
}

static PyObject *py_check(PyObject *self, PyObject *const *args, Py_ssize_t nargs, PyObject *kwnames) {
    (void)self;
    if (nargs != 1) {
        PyErr_SetString(PyExc_TypeError, "check() takes 1 positional argument (data)");
        return NULL;
    }
    uint8_t spec = 0;
    if (kwnames) {
        Py_ssize_t nkw = PyTuple_GET_SIZE(kwnames);
        for (Py_ssize_t i = 0; i < nkw; i++) {
            const char *kw = PyUnicode_AsUTF8(PyTuple_GET_ITEM(kwnames, i));
            if (!kw) return NULL;
            if (strcmp(kw, "spec") == 0) {
                if (parse_spec_obj(args[nargs + i], &spec) != 0) return NULL;
            } else {
                PyErr_Format(PyExc_TypeError, "Unexpected keyword argument '%s'", kw);
                return NULL;
            }
        }
    }
    const uint8_t *data = NULL;
    size_t len = 0;
    Py_buffer view;
    int got_buf = 0;
    if (get_bytes_view(args[0], &data, &len, &view, &got_buf) != 0) return NULL;

    ThreadState *st = ensure_thread_state();
    if (!st) {
        if (got_buf) PyBuffer_Release(&view);
        return NULL;
    }

    int32_t ok = blood_toml_check(data, len, spec);
    if (got_buf) PyBuffer_Release(&view);
    if (ok == 1) {
        Py_RETURN_TRUE;
    }
    Py_RETURN_FALSE;
}

static PyObject *py_set_value(PyObject *self, PyObject *const *args, Py_ssize_t nargs, PyObject *kwnames) {
    (void)self;
    if (nargs != 3) {
        PyErr_SetString(PyExc_TypeError, "set_value(src, path, value_toml) takes 3 positional arguments");
        return NULL;
    }
    uint8_t spec = 0;
    if (kwnames) {
        Py_ssize_t nkw = PyTuple_GET_SIZE(kwnames);
        for (Py_ssize_t i = 0; i < nkw; i++) {
            const char *kw = PyUnicode_AsUTF8(PyTuple_GET_ITEM(kwnames, i));
            if (!kw) return NULL;
            if (strcmp(kw, "spec") == 0) {
                if (parse_spec_obj(args[nargs + i], &spec) != 0) return NULL;
            } else {
                PyErr_Format(PyExc_TypeError, "Unexpected keyword argument '%s'", kw);
                return NULL;
            }
        }
    }
    const uint8_t *src = NULL, *path = NULL, *val = NULL;
    size_t src_len = 0, path_len = 0, val_len = 0;
    Py_buffer v1, v2, v3;
    int b1 = 0, b2 = 0, b3 = 0;
    if (get_bytes_view(args[0], &src, &src_len, &v1, &b1) != 0) return NULL;
    if (get_bytes_view(args[1], &path, &path_len, &v2, &b2) != 0) {
        if (b1) PyBuffer_Release(&v1);
        return NULL;
    }
    if (get_bytes_view(args[2], &val, &val_len, &v3, &b3) != 0) {
        if (b1) PyBuffer_Release(&v1);
        if (b2) PyBuffer_Release(&v2);
        return NULL;
    }

    ThreadState *st = ensure_thread_state();
    if (!st) {
        if (b1) PyBuffer_Release(&v1);
        if (b2) PyBuffer_Release(&v2);
        if (b3) PyBuffer_Release(&v3);
        return NULL;
    }

    st->has_error = 0;
    Py_CLEAR(st->result_str);
    int32_t rc = blood_toml_set_value(src, src_len, path, path_len, val, val_len, spec);
    if (b1) PyBuffer_Release(&v1);
    if (b2) PyBuffer_Release(&v2);
    if (b3) PyBuffer_Release(&v3);
    if (rc != 0 || !st->result_str) {
        Py_CLEAR(st->result_str);
        raise_blood_error(st);
        return NULL;
    }
    PyObject *out = st->result_str;
    st->result_str = NULL;
    return out;
}

static PyObject *py_format(PyObject *self, PyObject *const *args, Py_ssize_t nargs, PyObject *kwnames) {
    (void)self;
    if (nargs != 1) {
        PyErr_SetString(PyExc_TypeError, "format(src) takes 1 positional argument");
        return NULL;
    }
    uint64_t indent = 2;
    uint8_t sort_keys = 0;
    uint8_t spec = 0;
    if (kwnames) {
        Py_ssize_t nkw = PyTuple_GET_SIZE(kwnames);
        for (Py_ssize_t i = 0; i < nkw; i++) {
            const char *kw = PyUnicode_AsUTF8(PyTuple_GET_ITEM(kwnames, i));
            if (!kw) return NULL;
            PyObject *kv = args[nargs + i];
            if (strcmp(kw, "indent") == 0) {
                long long v = PyLong_AsLongLong(kv);
                if (v == -1 && PyErr_Occurred()) return NULL;
                if (v < 0 || v > 64) {
                    PyErr_SetString(PyExc_ValueError, "indent must be between 0 and 64");
                    return NULL;
                }
                indent = (uint64_t)v;
            } else if (strcmp(kw, "sort_keys") == 0) {
                int b = PyObject_IsTrue(kv);
                if (b < 0) return NULL;
                sort_keys = (uint8_t)(b ? 1 : 0);
            } else if (strcmp(kw, "spec") == 0) {
                if (parse_spec_obj(kv, &spec) != 0) return NULL;
            } else {
                PyErr_Format(PyExc_TypeError, "Unexpected keyword argument '%s'", kw);
                return NULL;
            }
        }
    }
    const uint8_t *src = NULL;
    size_t src_len = 0;
    Py_buffer view;
    int got_buf = 0;
    if (get_bytes_view(args[0], &src, &src_len, &view, &got_buf) != 0) return NULL;

    ThreadState *st = ensure_thread_state();
    if (!st) {
        if (got_buf) PyBuffer_Release(&view);
        return NULL;
    }

    st->has_error = 0;
    Py_CLEAR(st->result_str);
    int32_t rc = blood_toml_format(src, src_len, indent, sort_keys, spec);
    if (got_buf) PyBuffer_Release(&view);
    if (rc != 0 || !st->result_str) {
        Py_CLEAR(st->result_str);
        raise_blood_error(st);
        return NULL;
    }
    PyObject *out = st->result_str;
    st->result_str = NULL;
    return out;
}

static void blood_toml_free(void *module) {
    (void)module;
#ifndef Py_GIL_DISABLED
    clear_key_cache();
#endif
    Py_CLEAR(g_tz_utc);
    Py_CLEAR(g_decode_error);
}

static PyMethodDef BloodTomlMethods[] = {
    {"loads", (PyCFunction)py_loads, METH_FASTCALL | METH_KEYWORDS, "Parse TOML bytes, buffer, or str into Python objects."},
    {"check", (PyCFunction)py_check, METH_FASTCALL | METH_KEYWORDS, "Validate TOML bytes, buffer, or str without building Python objects."},
    {"set_value", (PyCFunction)py_set_value, METH_FASTCALL | METH_KEYWORDS, "Comment-preserving edit of a TOML value at path."},
    {"format", (PyCFunction)py_format, METH_FASTCALL | METH_KEYWORDS, "Comment-preserving canonical TOML formatter."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef blood_toml_module = {
    PyModuleDef_HEAD_INIT,
    "blood_toml._blood_toml",
    "Blood-powered TOML 1.1/1.0 parser, validator, comment-preserving editor, and formatter.",
    -1,
    BloodTomlMethods,
    NULL,
    NULL,
    NULL,
    blood_toml_free
};

PyMODINIT_FUNC PyInit__blood_toml(void) {
    PyDateTime_IMPORT;
    if (!PyDateTimeAPI) {
        return NULL;
    }
    if (!g_tz_utc) {
        g_tz_utc = PyDateTime_TimeZone_UTC;
        Py_XINCREF(g_tz_utc);
    }
    if (!g_decode_error) {
        g_decode_error = PyErr_NewExceptionWithDoc(
            "blood_toml.TOMLDecodeError",
            "Raised when TOML input cannot be decoded or edited.",
            PyExc_ValueError,
            NULL
        );
        if (!g_decode_error) {
            Py_CLEAR(g_tz_utc);
            return NULL;
        }
    }
    PyObject *m = PyModule_Create(&blood_toml_module);
    if (!m) {
        return NULL;
    }
    if (PyModule_AddObjectRef(m, "TOMLDecodeError", g_decode_error) < 0) {
        Py_DECREF(m);
        return NULL;
    }
#ifdef Py_GIL_DISABLED
    PyUnstable_Module_SetGIL(m, Py_MOD_GIL_NOT_USED);
#endif
    return m;
}
