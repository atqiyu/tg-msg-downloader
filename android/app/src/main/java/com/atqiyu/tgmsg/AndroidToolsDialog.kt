package com.atqiyu.tgmsg

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.ImageButton
import android.widget.TextView

/** Custom bottom-sheet style dialog matching the WebUI dark theme. */
class AndroidToolsDialog(
    context: Context,
    private val statusText: String,
    private val versionText: String,
    private val actions: Actions,
) : Dialog(context, R.style.TgmsgSheetDialog) {

    interface Actions {
        fun onRestartService()
        fun onExportLogs()
        fun onViewConfig()
        fun onExportConfig()
        fun onOpenStorage()
        fun onExportSession()
        fun onImportSession()
        fun onNotificationSettings()
        fun onBatterySettings()
        fun onOpenDownloads()
        fun onAbout()
        fun onResetEnvironment()
        fun onExitService()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.dialog_android_tools)
        window?.apply {
            val metrics = context.resources.displayMetrics
            val sheetHeight = (metrics.heightPixels * 0.86f).toInt()
                .coerceAtLeast((metrics.density * 420).toInt())
            setLayout(
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                sheetHeight,
            )
            setGravity(Gravity.BOTTOM)
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            setDimAmount(0.62f)
        }

        val statusView = findViewById<TextView>(R.id.tools_status)
        statusView.text = "$statusText · v$versionText"
        val statusColor = when {
            statusText.contains("运行中") -> R.color.success
            statusText.contains("失败") || statusText.contains("异常") -> R.color.danger
            else -> R.color.muted
        }
        statusView.setTextColor(context.getColor(statusColor))

        val root = findViewById<View>(R.id.sheet_root)
        val baseBottomPadding = root.paddingBottom
        root.setOnApplyWindowInsetsListener { view, insets ->
            val bottom = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                insets.getInsets(WindowInsets.Type.navigationBars()).bottom
            } else {
                @Suppress("DEPRECATION")
                insets.systemWindowInsetBottom
            }
            view.setPadding(
                view.paddingLeft,
                view.paddingTop,
                view.paddingRight,
                baseBottomPadding + bottom,
            )
            insets
        }
        root.requestApplyInsets()

        findViewById<ImageButton>(R.id.btn_close_tools).setOnClickListener { dismiss() }
        bindTile(R.id.tile_restart) { actions.onRestartService() }
        bindTile(R.id.tile_logs) { actions.onExportLogs() }
        bindTile(R.id.tile_view_config) { actions.onViewConfig() }
        bindTile(R.id.tile_export_config) { actions.onExportConfig() }
        bindTile(R.id.tile_storage) { actions.onOpenStorage() }
        bindTile(R.id.tile_export_session) { actions.onExportSession() }
        bindTile(R.id.tile_import_session) { actions.onImportSession() }
        bindTile(R.id.tile_notifications) { actions.onNotificationSettings() }
        bindTile(R.id.tile_battery) { actions.onBatterySettings() }
        bindTile(R.id.tile_downloads) { actions.onOpenDownloads() }
        bindTile(R.id.tile_about) { actions.onAbout() }
        bindTile(R.id.tile_reset_environment) { actions.onResetEnvironment() }
        bindTile(R.id.btn_exit_service) { actions.onExitService() }
    }

    private fun bindTile(id: Int, action: () -> Unit) {
        findViewById<View>(id).setOnClickListener {
            dismiss()
            action()
        }
    }
}
