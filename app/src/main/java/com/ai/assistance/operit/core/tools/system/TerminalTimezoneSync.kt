package com.ai.assistance.operit.core.tools.system

import android.os.Build
import androidx.annotation.RequiresApi
import com.ai.assistance.operit.terminal.provider.type.HiddenExecResult
import com.ai.assistance.operit.util.AppLogger
import java.util.TimeZone
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Synchronizes Android's active timezone into Ubuntu PRoot terminal sessions so
 * CLI tools, logs, and timestamps match the device's local clock instead of
 * defaulting to UTC or Asia/Shanghai.
 */
object TerminalTimezoneSync {

    private const val TAG = "TerminalTimezoneSync"
    private const val EXECUTOR_KEY = "operitplus_tz_sync"
    private const val SYNC_TIMEOUT_MS = 10_000L

    // Strict allowlist matching IANA/POSIX timezone IDs (e.g. America/New_York,
    // America/Argentina/Buenos_Aires, Etc/GMT+8, UTC) while making shell injection
    // and path traversal impossible.
    private val VALID_TIMEZONE_ID_REGEX =
        Regex("^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+){0,2}$")

    @Volatile
    private var lastSyncedTimezoneId: String? = null

    fun isValidTimezoneId(timezoneId: String?): Boolean {
        val trimmed = timezoneId?.trim().orEmpty()
        if (trimmed.isEmpty() || trimmed.contains("..")) {
            return false
        }
        return VALID_TIMEZONE_ID_REGEX.matches(trimmed)
    }

    fun resolveAndroidTimezoneId(rawId: String? = TimeZone.getDefault().id): String? {
        val trimmed = rawId?.trim().orEmpty()
        return trimmed.takeIf { isValidTimezoneId(it) }
    }

    /**
     * Builds an idempotent single-line POSIX sh command that:
     * 1. Checks whether $TZ, persisted profile config, and /etc/localtime + /etc/timezone
     *    already match [timezoneId].
     * 2. Only when out-of-sync:
     *    - Exports TZ='<timezoneId>'
     *    - Persists export TZ='<timezoneId>' to /etc/profile.d/operitplus-tz.sh, or falls
     *      back to a clean marker block in ~/.bashrc if /etc/profile.d is not writable
     *    - Updates /etc/localtime symlink -> /usr/share/zoneinfo/<timezoneId> and writes
     *      /etc/timezone when that zoneinfo file exists and /etc is writable
     */
    fun buildTimezoneSyncCommand(timezoneId: String): String {
        require(isValidTimezoneId(timezoneId)) {
            "Rejected unsafe or invalid timezone ID: '$timezoneId'"
        }
        return buildString {
            append("_tz='").append(timezoneId).append("'; ")
            append("_cur_etc=''; ")
            append("[ -r /etc/timezone ] && _cur_etc=\$(tr -d '\\r\\n' < /etc/timezone 2>/dev/null || true); ")
            append("_prof='/etc/profile.d/operitplus-tz.sh'; ")
            append("_rc=\"\${HOME:-/root}/.bashrc\"; ")
            append("_want=\"export TZ='\$_tz'\"; ")
            append("_persisted=0; ")
            append("if [ -r \"\$_prof\" ] && [ \"\$(tr -d '\\r\\n' < \"\$_prof\" 2>/dev/null || true)\" = \"\$_want\" ]; then ")
            append("_persisted=1; ")
            append("elif [ -r \"\$_rc\" ] && grep -Fq \"\$_want # operitplus-tz\" \"\$_rc\" 2>/dev/null; then ")
            append("_persisted=1; ")
            append("fi; ")
            append("_zone_ok=1; ")
            append("if [ -f \"/usr/share/zoneinfo/\$_tz\" ] && [ -w /etc ]; then ")
            append("_cur_link=\$(readlink /etc/localtime 2>/dev/null || true); ")
            append("if [ \"\$_cur_etc\" != \"\$_tz\" ] || [ \"\$_cur_link\" != \"/usr/share/zoneinfo/\$_tz\" ]; then ")
            append("_zone_ok=0; ")
            append("fi; ")
            append("fi; ")
            append("if [ \"\${TZ:-}\" != \"\$_tz\" ] || [ \"\$_persisted\" -ne 1 ] || [ \"\$_zone_ok\" -ne 1 ]; then ")
            append("export TZ=\"\$_tz\"; ")
            append("if [ -d /etc/profile.d ] && [ -w /etc/profile.d ]; then ")
            append("printf \"export TZ='%s'\\n\" \"\$_tz\" > \"\$_prof\" 2>/dev/null || true; ")
            append("else ")
            append("[ -f \"\$_rc\" ] || : > \"\$_rc\" 2>/dev/null || true; ")
            append("if [ -w \"\$_rc\" ]; then ")
            append("_tmp=\"\${_rc}.operitplus-tz.tmp\"; ")
            append("(grep -Fv 'operitplus-tz' \"\$_rc\" 2>/dev/null || true) > \"\$_tmp\" ")
            append("&& printf '# >>> operitplus-tz >>>\\nexport TZ='\\''%s'\\'' # operitplus-tz\\n# <<< operitplus-tz <<<\\n' \"\$_tz\" >> \"\$_tmp\" ")
            append("&& mv \"\$_tmp\" \"\$_rc\" 2>/dev/null || rm -f \"\$_tmp\" 2>/dev/null; ")
            append("fi; ")
            append("fi; ")
            append("if [ -f \"/usr/share/zoneinfo/\$_tz\" ] && [ -w /etc ]; then ")
            append("ln -sfn \"/usr/share/zoneinfo/\$_tz\" /etc/localtime 2>/dev/null || true; ")
            append("printf '%s\\n' \"\$_tz\" > /etc/timezone 2>/dev/null || true; ")
            append("fi; ")
            append("echo \"operitplus-tz:updated:\$_tz\"; ")
            append("else ")
            append("echo \"operitplus-tz:unchanged:\$_tz\"; ")
            append("fi; ")
            append("unset _tz _cur_etc _cur_link _prof _rc _want _persisted _zone_ok _tmp")
        }
    }

    /**
     * Synchronizes Android's active timezone if not already synced for the current timezone ID.
     */
    @RequiresApi(Build.VERSION_CODES.O)
    suspend fun syncIfNeeded(terminal: Terminal, sessionId: String? = null): Boolean {
        val currentTimezoneId = resolveAndroidTimezoneId()
        if (currentTimezoneId == null) {
            AppLogger.w(
                TAG,
                "Skipping timezone sync: unsupported Android timezone ID '${TimeZone.getDefault().id}'"
            )
            return false
        }
        if (sessionId == null && lastSyncedTimezoneId == currentTimezoneId) {
            return true
        }
        return syncTimezone(terminal, sessionId)
    }

    /**
     * Synchronizes Android's active timezone into Ubuntu PRoot.
     *
     * Runs on [Dispatchers.IO] and logs explicit diagnostics on failure without
     * throwing or breaking terminal startup if Ubuntu is not initialized yet.
     */
    @RequiresApi(Build.VERSION_CODES.O)
    suspend fun syncTimezone(terminal: Terminal, sessionId: String? = null): Boolean =
        withContext(Dispatchers.IO) {
            val rawTimezoneId = TimeZone.getDefault().id
            val timezoneId = resolveAndroidTimezoneId(rawTimezoneId)
            if (timezoneId == null) {
                AppLogger.w(
                    TAG,
                    "Skipping timezone sync: Android timezone ID '$rawTimezoneId' failed allowlist validation"
                )
                return@withContext false
            }

            val command = buildTimezoneSyncCommand(timezoneId)
            try {
                if (sessionId != null) {
                    val output = terminal.executeCommand(sessionId, command)?.trim().orEmpty()
                    lastSyncedTimezoneId = timezoneId
                    AppLogger.d(
                        TAG,
                        "Synced timezone '$timezoneId' in session=$sessionId (output='${output.take(120)}')"
                    )
                    return@withContext true
                }

                val result = terminal.executeHiddenCommand(
                    command = command,
                    executorKey = EXECUTOR_KEY,
                    timeoutMs = SYNC_TIMEOUT_MS
                )
                val succeeded = result.isOk &&
                    result.state != HiddenExecResult.State.TIMEOUT &&
                    result.exitCode == 0
                if (succeeded) {
                    lastSyncedTimezoneId = timezoneId
                    val statusLine = result.output.trim().ifBlank { result.rawOutputPreview.trim() }
                    AppLogger.d(
                        TAG,
                        "Synced Ubuntu PRoot timezone to '$timezoneId' (${statusLine.take(120)})"
                    )
                    true
                } else {
                    AppLogger.w(
                        TAG,
                        "Ubuntu PRoot timezone sync for '$timezoneId' did not complete " +
                            "(state=${result.state.name}, exitCode=${result.exitCode}, " +
                            "error='${result.error.trim().take(200)}', " +
                            "preview='${result.rawOutputPreview.trim().take(200)}')"
                    )
                    false
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                AppLogger.w(
                    TAG,
                    "Ubuntu PRoot timezone sync for '$timezoneId' skipped due to runtime error " +
                        "(sessionId=${sessionId ?: "hidden"}): ${e.message ?: e::class.java.simpleName}",
                    e
                )
                false
            }
        }

    fun resetSyncState() {
        lastSyncedTimezoneId = null
    }
}
