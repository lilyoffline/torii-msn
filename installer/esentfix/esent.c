/*
 * Torii's esent.dll for Windows Live Messenger 2009 (its contact store, contact.dll in wlcomm.exe), in WLM's folders.
 *
 * On Windows 11 24H2 and newer WLM 2009 can't load its contact list (error 84cc0020). What happens (seen with this
 * DLL's log on 24H2): contact.dll sets a session context, begins a transaction (so it belongs to that context), lets
 * the context go, then calls JetOpenDatabase in the transaction. 24H2's ESENT checks that call against the
 * transaction's context and refuses it with JET_errSessionSharingViolation (-1910); older ESENT didn't check there.
 * Every later call fails with it, and Messenger shows 84cc0020.
 *
 * So this DLL notes what each session is up to (WLM's context, the context its transaction belongs to), and when a
 * call comes in such a transaction with no context set, sets the transaction's own context for the call, on that
 * thread, and lets it go after: what ESENT asks for. (Waiting and trying again didn't help, nor did a context of our
 * own on every call: WLM sets its own, and ours got in the way.)
 *
 * esent.dll isn't one of Windows' KnownDLLs, so this copy beside the program is loaded first; everything goes on to
 * Windows' own esent.dll. The log is %TEMP%\torii-esent.log.
 *
 * 32-bit, like WLM. Build: build.cmd (Visual C++ x86).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

typedef long JET_ERR;
typedef ULONG_PTR JET_INSTANCE, JET_SESID, JET_API_PTR;
typedef unsigned long JET_GRBIT;

#define JET_errSessionSharingViolation (-1910)
#define JET_errSessionContextAlreadySet (-1912)
#define JET_errSessionInUse (-1914)
/* The context Torii sets: any value works, ESENT only compares it. */
#define TORII_CONTEXT ((JET_API_PTR)0x52455052)

static HMODULE g_real;
static CRITICAL_SECTION g_log_lock;
static wchar_t g_log_path[MAX_PATH];
static volatile LONG g_logged;

static void logf(const char *fmt, ...)
{
	char line[1024];
	va_list args;
	va_start(args, fmt);
	_vsnprintf_s(line, sizeof line, _TRUNCATE, fmt, args);
	va_end(args);
	EnterCriticalSection(&g_log_lock);
	FILE *f = NULL;
	if (_wfopen_s(&f, g_log_path, L"a") == 0 && f) {
		SYSTEMTIME t;
		GetLocalTime(&t);
		fprintf(f, "%02d:%02d:%02d.%03d [%lu:%lu] %s\n", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds,
			GetCurrentProcessId(), GetCurrentThreadId(), line);
		fclose(f);
	}
	LeaveCriticalSection(&g_log_lock);
}

/* Every function contact.dll uses, resolved from Windows' esent.dll. */
#define ESENT_FUNCTIONS(X) \
	X(JetAttachDatabase) X(JetBackupInstance) X(JetBeginSession) X(JetBeginTransaction) X(JetBeginTransaction2) \
	X(JetCloseDatabase) X(JetCloseTable) X(JetCommitTransaction) X(JetCreateDatabase) X(JetCreateIndex2) \
	X(JetCreateInstance) X(JetCreateTableColumnIndex2) X(JetDefragment) X(JetDefragment2) X(JetDelete) \
	X(JetDetachDatabase) X(JetEndSession) X(JetEnumerateColumns) X(JetGetColumnInfo) X(JetGetDatabaseInfo) \
	X(JetGetRecordPosition) X(JetGetSystemParameter) X(JetGetTableColumnInfo) X(JetGetTableIndexInfo) \
	X(JetGrowDatabase) X(JetIdle) X(JetInit) X(JetMakeKey) X(JetMove) X(JetOpenDatabase) X(JetOpenTable) \
	X(JetPrepareUpdate) X(JetResetSessionContext) X(JetRestoreInstance) X(JetRetrieveColumn) \
	X(JetRetrieveColumns) X(JetRetrieveKey) X(JetRollback) X(JetSeek) X(JetSetColumn) X(JetSetColumns) \
	X(JetSetCurrentIndex) X(JetSetIndexRange) X(JetSetSessionContext) X(JetSetSystemParameter) \
	X(JetStopBackupInstance) X(JetStopServiceInstance) X(JetTerm) X(JetTerm2) X(JetUpdate)

#define DECLARE_POINTER(name) FARPROC p_##name;
ESENT_FUNCTIONS(DECLARE_POINTER)

/* Calls that work on an instance, not a session: straight on to Windows' function. */
#define FORWARD(name) __declspec(naked) void fwd_##name(void) { __asm { jmp dword ptr [p_##name] } }
FORWARD(JetBackupInstance) FORWARD(JetGetSystemParameter) FORWARD(JetStopBackupInstance)
FORWARD(JetStopServiceInstance)

/* The session calls, by how many arguments they take (all 4 bytes on x86; the first is always the session). */
#define P1 ULONG_PTR a1
#define P2 P1, ULONG_PTR a2
#define P3 P2, ULONG_PTR a3
#define P4 P3, ULONG_PTR a4
#define P5 P4, ULONG_PTR a5
#define P6 P5, ULONG_PTR a6
#define P7 P6, ULONG_PTR a7
#define P8 P7, ULONG_PTR a8
#define P9 P8, ULONG_PTR a9
#define P10 P9, ULONG_PTR a10
#define V1 a1
#define V2 V1, a2
#define V3 V2, a3
#define V4 V3, a4
#define V5 V4, a5
#define V6 V5, a6
#define V7 V6, a7
#define V8 V7, a8
#define V9 V8, a9
#define V10 V9, a10

#define LOG_SOME(...) do { if (InterlockedIncrement(&g_logged) <= 500) logf(__VA_ARGS__); } while (0)

/* What each session is up to, to say who holds it when ESENT answers -1910: WLM's own session context (it sets
   them itself), the thread that began its transaction, and any call on it right now. */
typedef struct {
	JET_SESID id;
	DWORD ctx_thread; JET_API_PTR ctx;
	DWORD trx_thread; int level; JET_API_PTR trx_ctx;
	DWORD in_thread; const char *in_name; DWORD in_since;
} SESSION;
static SESSION g_sessions[512];
static CRITICAL_SECTION g_track_lock;

static SESSION *session(JET_SESID id)
{
	SESSION *free_one = NULL;
	for (int i = 0; i < 512; i++) {
		if (g_sessions[i].id == id)
			return &g_sessions[i];
		if (!free_one && !g_sessions[i].id)
			free_one = &g_sessions[i];
	}
	if (!free_one)
		free_one = &g_sessions[(id >> 4) % 512];
	ZeroMemory(free_one, sizeof *free_one);
	free_one->id = id;
	return free_one;
}

static void describe(const char *what, JET_SESID id)
{
	EnterCriticalSection(&g_track_lock);
	SESSION s = *session(id);
	LeaveCriticalSection(&g_track_lock);
	LOG_SOME("%s on session 0x%lx: WLM's context 0x%lx set by thread %lu; transaction level %d begun by thread %lu; "
		"in %s on thread %lu for %lu ms", what, (unsigned long)id, (unsigned long)s.ctx, s.ctx_thread, s.level,
		s.trx_thread, s.in_name ? s.in_name : "nothing", s.in_thread, s.in_name ? GetTickCount() - s.in_since : 0);
}

static void track(const char *name, JET_SESID id, ULONG_PTR grbit, JET_ERR err)
{
	EnterCriticalSection(&g_track_lock);
	SESSION *s = session(id);
	if (err >= 0) {
		if (!strcmp(name, "JetBeginTransaction") || !strcmp(name, "JetBeginTransaction2")) {
			if (s->level++ == 0) {
				s->trx_thread = GetCurrentThreadId();
				/* The context the transaction belongs to from now on (none: the thread). */
				s->trx_ctx = s->ctx_thread == s->trx_thread ? s->ctx : 0;
			}
		} else if (!strcmp(name, "JetCommitTransaction")) {
			if (s->level > 0) s->level--;
		} else if (!strcmp(name, "JetRollback")) {
			s->level = (grbit & 1) ? 0 : s->level > 0 ? s->level - 1 : 0;
		} else if (!strcmp(name, "JetEndSession")) {
			s->id = 0;
		}
	}
	LeaveCriticalSection(&g_track_lock);
}

static volatile LONG g_borrows_logged;

/* The fix. WLM 2009 sets its session context, begins a transaction (which then belongs to that context), lets the
   context go and goes on in the transaction without one: JetOpenDatabase, for one. 24H2's ESENT checks those calls
   against the transaction's context and refuses them (-1910). So when a call comes on a session whose transaction
   belongs to a context and none is set, that same context is set for the call, on this thread, and let go after.
   Returns the context set (0: none). */
static JET_API_PTR borrow_context(JET_SESID id, const char *name)
{
	JET_API_PTR ctx = 0;
	if (!strcmp(name, "JetEndSession"))
		return 0;
	EnterCriticalSection(&g_track_lock);
	SESSION *s = session(id);
	if (s->level > 0 && s->trx_ctx && !s->ctx)
		ctx = s->trx_ctx;
	LeaveCriticalSection(&g_track_lock);
	if (!ctx)
		return 0;
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_SESID, JET_API_PTR))p_JetSetSessionContext)(id, ctx);
	if (InterlockedIncrement(&g_borrows_logged) <= 3 || err < 0)
		LOG_SOME("%s on session 0x%lx: in a transaction of context 0x%lx, set for the call = %ld", name,
			(unsigned long)id, (unsigned long)ctx, err);
	return err >= 0 ? ctx : 0;
}

/* Every session call: with the transaction's context when it needs one (above); what the session is doing is noted,
   and a -1910 says who holds it. */
#define SESSION_CALL(name, n) \
	JET_ERR __stdcall ses_##name(P##n) \
	{ \
		typedef JET_ERR (__stdcall *fn)(P##n); \
		DWORD me = GetCurrentThreadId(), other = 0; const char *other_name = NULL; \
		EnterCriticalSection(&g_track_lock); \
		SESSION *s = session((JET_SESID)a1); \
		if (s->in_name) { other = s->in_thread; other_name = s->in_name; } \
		else { s->in_thread = me; s->in_name = #name; s->in_since = GetTickCount(); } \
		LeaveCriticalSection(&g_track_lock); \
		if (other_name) \
			LOG_SOME(#name " on session 0x%lx while thread %lu is in %s", (unsigned long)a1, other, other_name); \
		JET_API_PTR borrowed = borrow_context((JET_SESID)a1, #name); \
		JET_ERR err = ((fn)p_##name)(V##n); \
		if (borrowed) \
			((JET_ERR (__stdcall *)(JET_SESID))p_JetResetSessionContext)((JET_SESID)a1); \
		if (err == JET_errSessionSharingViolation) \
			describe(#name ": -1910", (JET_SESID)a1); \
		if (!other_name) { \
			EnterCriticalSection(&g_track_lock); \
			SESSION *t = session((JET_SESID)a1); \
			if (t->in_thread == me) t->in_name = NULL; \
			LeaveCriticalSection(&g_track_lock); \
		} \
		track(#name, (JET_SESID)a1, (ULONG_PTR)(n > 1 ? ARG2(V##n) : 0), err); \
		after_##name(V##n, err); \
		return err; \
	}
#define ARG2(...) ARG2_((__VA_ARGS__, 0, 0))
#define ARG2_(args) ARG2__ args
#define ARG2__(a, b, ...) b

/* WLM's own session contexts, logged and noted. */
JET_ERR __stdcall log_JetSetSessionContext(JET_SESID ses, JET_API_PTR ctx)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_SESID, JET_API_PTR))p_JetSetSessionContext)(ses, ctx);
	EnterCriticalSection(&g_track_lock);
	SESSION *s = session(ses);
	if (err >= 0) { s->ctx = ctx; s->ctx_thread = GetCurrentThreadId(); }
	LeaveCriticalSection(&g_track_lock);
	if (err < 0)
		LOG_SOME("JetSetSessionContext(session 0x%lx, 0x%lx) = %ld", (unsigned long)ses, (unsigned long)ctx, err);
	return err;
}

JET_ERR __stdcall log_JetResetSessionContext(JET_SESID ses)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_SESID))p_JetResetSessionContext)(ses);
	EnterCriticalSection(&g_track_lock);
	SESSION *s = session(ses);
	if (err >= 0) { s->ctx = 0; s->ctx_thread = 0; }
	LeaveCriticalSection(&g_track_lock);
	if (err < 0)
		LOG_SOME("JetResetSessionContext(session 0x%lx) = %ld", (unsigned long)ses, err);
	return err;
}

/* What's logged after each session call (most: nothing; the database set-up: what it was asked and got). */
#define QUIET(name, n) static void after_##name(P##n, JET_ERR err) { (void)err; }
#define S(x) ((const char *)(x) ? (const char *)(x) : "(null)")

QUIET(JetBeginTransaction, 1) QUIET(JetBeginTransaction2, 2) QUIET(JetCloseDatabase, 3) QUIET(JetCloseTable, 2)
QUIET(JetCommitTransaction, 2) QUIET(JetDelete, 2) QUIET(JetEndSession, 2) QUIET(JetEnumerateColumns, 10)
QUIET(JetGetColumnInfo, 7) QUIET(JetGetRecordPosition, 4) QUIET(JetGetTableColumnInfo, 6)
QUIET(JetGetTableIndexInfo, 6) QUIET(JetIdle, 2) QUIET(JetMakeKey, 5) QUIET(JetMove, 4) QUIET(JetPrepareUpdate, 3)
QUIET(JetRetrieveColumn, 8) QUIET(JetRetrieveColumns, 4) QUIET(JetRetrieveKey, 6) QUIET(JetRollback, 2)
QUIET(JetSeek, 3) QUIET(JetSetColumn, 7) QUIET(JetSetColumns, 4) QUIET(JetSetCurrentIndex, 3)
QUIET(JetSetIndexRange, 3) QUIET(JetUpdate, 5) QUIET(JetDefragment, 6)

static void after_JetCreateDatabase(P5, JET_ERR err) { logf("JetCreateDatabase(%s, grbit 0x%lx) = %ld", S(a2), (unsigned long)a5, err); }
static void after_JetAttachDatabase(P3, JET_ERR err) { logf("JetAttachDatabase(%s, grbit 0x%lx) = %ld", S(a2), (unsigned long)a3, err); }
static void after_JetDetachDatabase(P2, JET_ERR err) { logf("JetDetachDatabase(%s) = %ld", S(a2), err); }
static void after_JetOpenDatabase(P5, JET_ERR err) { if (err < 0) logf("JetOpenDatabase(%s, grbit 0x%lx) = %ld", S(a2), (unsigned long)a5, err); }
static void after_JetGetDatabaseInfo(P5, JET_ERR err) { if (err < 0) logf("JetGetDatabaseInfo(level %lu) = %ld", (unsigned long)a5, err); }
static void after_JetGrowDatabase(P4, JET_ERR err) { logf("JetGrowDatabase(%lu pages) = %ld", (unsigned long)a3, err); }
static void after_JetOpenTable(P7, JET_ERR err) { if (err < 0) logf("JetOpenTable(%s, grbit 0x%lx) = %ld", S(a3), (unsigned long)a6, err); }
static void after_JetCreateIndex2(P4, JET_ERR err) { logf("JetCreateIndex2(%lu indexes) = %ld", (unsigned long)a4, err); }
static void after_JetDefragment2(P7, JET_ERR err) { if (err < 0) logf("JetDefragment2(grbit 0x%lx) = %ld", (unsigned long)a7, err); }
/* JET_TABLECREATE2: cbStruct, szTableName, ... */
static void after_JetCreateTableColumnIndex2(P3, JET_ERR err)
{
	const char *const *create = (const char *const *)a3;
	logf("JetCreateTableColumnIndex2(table %s) = %ld", create ? S(create[1]) : "(null)", err);
}

SESSION_CALL(JetAttachDatabase, 3) SESSION_CALL(JetBeginTransaction, 1) SESSION_CALL(JetBeginTransaction2, 2)
SESSION_CALL(JetCloseDatabase, 3) SESSION_CALL(JetCloseTable, 2) SESSION_CALL(JetCommitTransaction, 2)
SESSION_CALL(JetCreateDatabase, 5) SESSION_CALL(JetCreateIndex2, 4) SESSION_CALL(JetCreateTableColumnIndex2, 3)
SESSION_CALL(JetDefragment, 6) SESSION_CALL(JetDefragment2, 7) SESSION_CALL(JetDelete, 2)
SESSION_CALL(JetDetachDatabase, 2) SESSION_CALL(JetEndSession, 2) SESSION_CALL(JetEnumerateColumns, 10)
SESSION_CALL(JetGetColumnInfo, 7) SESSION_CALL(JetGetDatabaseInfo, 5) SESSION_CALL(JetGetRecordPosition, 4)
SESSION_CALL(JetGetTableColumnInfo, 6) SESSION_CALL(JetGetTableIndexInfo, 6) SESSION_CALL(JetGrowDatabase, 4)
SESSION_CALL(JetIdle, 2) SESSION_CALL(JetMakeKey, 5) SESSION_CALL(JetMove, 4) SESSION_CALL(JetOpenDatabase, 5)
SESSION_CALL(JetOpenTable, 7) SESSION_CALL(JetPrepareUpdate, 3) SESSION_CALL(JetRetrieveColumn, 8)
SESSION_CALL(JetRetrieveColumns, 4) SESSION_CALL(JetRetrieveKey, 6) SESSION_CALL(JetRollback, 2)
SESSION_CALL(JetSeek, 3) SESSION_CALL(JetSetColumn, 7) SESSION_CALL(JetSetColumns, 4)
SESSION_CALL(JetSetCurrentIndex, 3) SESSION_CALL(JetSetIndexRange, 3) SESSION_CALL(JetUpdate, 5)

/* Instance calls that set things up: logged. */
JET_ERR __stdcall log_JetCreateInstance(JET_INSTANCE *inst, const char *name)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE *, const char *))p_JetCreateInstance)(inst, name);
	logf("JetCreateInstance(%s) = %ld", S(name), err);
	return err;
}

JET_ERR __stdcall log_JetSetSystemParameter(JET_INSTANCE *inst, JET_SESID ses, unsigned long param, JET_API_PTR value, const char *text)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE *, JET_SESID, unsigned long, JET_API_PTR, const char *))p_JetSetSystemParameter)(inst, ses, param, value, text);
	if (err < 0)
		logf("JetSetSystemParameter(param %lu, value %lu, text %s) = %ld", param, (unsigned long)value, S(text), err);
	return err;
}

JET_ERR __stdcall log_JetInit(JET_INSTANCE *inst)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE *))p_JetInit)(inst);
	logf("JetInit = %ld", err);
	return err;
}

JET_ERR __stdcall log_JetTerm(JET_INSTANCE inst)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE))p_JetTerm)(inst);
	logf("JetTerm = %ld", err);
	return err;
}

JET_ERR __stdcall log_JetTerm2(JET_INSTANCE inst, JET_GRBIT grbit)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE, JET_GRBIT))p_JetTerm2)(inst, grbit);
	logf("JetTerm2(grbit 0x%lx) = %ld", grbit, err);
	return err;
}

JET_ERR __stdcall log_JetRestoreInstance(JET_INSTANCE inst, const char *backup, const char *dest, void *status)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE, const char *, const char *, void *))p_JetRestoreInstance)(inst, backup, dest, status);
	logf("JetRestoreInstance(%s -> %s) = %ld", S(backup), S(dest), err);
	return err;
}

JET_ERR __stdcall log_JetBeginSession(JET_INSTANCE inst, JET_SESID *ses, const char *user, const char *password)
{
	JET_ERR err = ((JET_ERR (__stdcall *)(JET_INSTANCE, JET_SESID *, const char *, const char *))p_JetBeginSession)(inst, ses, user, password);
	if (err < 0)
		logf("JetBeginSession = %ld", err);
	return err;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
	(void)reserved;
	if (reason == DLL_PROCESS_ATTACH) {
		DisableThreadLibraryCalls(self);
		InitializeCriticalSection(&g_log_lock);
		InitializeCriticalSection(&g_track_lock);
		DWORD n = GetTempPathW(MAX_PATH, g_log_path);
		wcscpy_s(g_log_path + n, MAX_PATH - n, L"torii-esent.log");

		/* Windows' own esent.dll, by its full path (System32, which is SysWOW64 for a 32-bit program). */
		wchar_t real[MAX_PATH];
		UINT len = GetSystemDirectoryW(real, MAX_PATH);
		wcscpy_s(real + len, MAX_PATH - len, L"\\esent.dll");
		g_real = LoadLibraryW(real);
		if (!g_real) {
			logf("couldn't load Windows' esent.dll (%lu)", GetLastError());
			return FALSE;
		}
#define RESOLVE(name) p_##name = GetProcAddress(g_real, #name); if (!p_##name) logf("Windows' esent.dll has no " #name);
		ESENT_FUNCTIONS(RESOLVE)
		wchar_t exe[MAX_PATH];
		GetModuleFileNameW(NULL, exe, MAX_PATH);
		logf("Torii esent.dll 7 loaded in %ls", exe);
	}
	return TRUE;
}
