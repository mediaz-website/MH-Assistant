package com.mediazzhub.mh_computer_assistant

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.provider.ContactsContract
import android.provider.Settings
import androidx.core.content.ContextCompat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Offline-capable Siri-style local Android operator for "Hello Siya" / "Siya".
 * Executes mobile actions (open/close apps, call contacts, battery/time/date,
 * flashlight, volume, settings) even when internet or PC connection is offline.
 */
object SiyaMobileOperator {

    fun tryExecute(context: Context, rawCommand: String): Pair<Boolean, String> {
        val text = rawCommand.trim()
        if (text.isEmpty()) return Pair(false, "")
        val low = text.lowercase(Locale.ROOT)

        // 1. Battery status
        if (low.contains("battery") || low.contains("बैटरी")) {
            val bm = context.getSystemService(Context.BATTERY_SERVICE) as? BatteryManager
            val level = bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
            return if (level >= 0) {
                Pair(true, "Phone ki battery abhi $level percent hai.")
            } else {
                Pair(true, "Battery level abhi read nahi ho pa raha hai.")
            }
        }

        // 2. Time & Date
        if (low.contains("time") || low.contains("samay") || low.contains("baje") || low.contains("समय")) {
            val now = SimpleDateFormat("hh:mm a", Locale.getDefault()).format(Date())
            return Pair(true, "Abhi $now ho rahe hain.")
        }
        if (low.contains("date") || low.contains("tarikh") || low.contains("तारीख")) {
            val today = SimpleDateFormat("dd MMMM yyyy", Locale.getDefault()).format(Date())
            return Pair(true, "Aaj ki date $today hai.")
        }

        // 3. Flashlight / Torch
        if (low.contains("torch") || low.contains("flashlight") || low.contains("flash")) {
            val turnOn = low.contains("on") || low.contains("chalu") || low.contains("jalao")
            val turnOff = low.contains("off") || low.contains("band")
            if (turnOn || turnOff) {
                return toggleTorch(context, enable = turnOn && !turnOff)
            }
        }

        // 4. Volume controls
        if (low.contains("volume") || low.contains("awaz") || low.contains("mute")) {
            val am = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
            if (am != null) {
                if (low.contains("mute") || low.contains("silent")) {
                    am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_MUTE, 0)
                    return Pair(true, "Media volume mute kar diya hai.")
                }
                if (low.contains("up") || low.contains("badhao") || low.contains("tez")) {
                    am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, AudioManager.FLAG_SHOW_UI)
                    return Pair(true, "Volume badha diya hai.")
                }
                if (low.contains("down") || low.contains("kam") || low.contains("slow")) {
                    am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, AudioManager.FLAG_SHOW_UI)
                    return Pair(true, "Volume kam kar diya hai.")
                }
            }
        }

        // 5. Go Home / Close current app view
        if (low.contains("go home") || low.contains("home screen") || low.contains("app band") || low.contains("close app")) {
            val home = Intent(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME)
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            context.startActivity(home)
            return Pair(true, "Home screen par aa gaye hain.")
        }

        // 6. Call contact or number
        val callMatch = Regex("(?:call|dial|phone\\s+lagao|call\\s+karo)\\s+(.+)").find(low)
            ?: Regex("(.+?)\\s+(?:ko\\s+)?(?:call|phone)\\s+(?:karo|lagao)").find(low)
        if (callMatch != null) {
            val target = callMatch.groupValues[1].trim()
            if (target.isNotEmpty() && !low.contains("laptop") && !low.contains("pc")) {
                return placeCallOrDial(context, target)
            }
        }

        // 7. Open installed mobile app (skip if user explicitly said laptop / pc)
        if (!low.contains("laptop") && !low.contains("pc") && !low.contains("computer")) {
            val openMatch = Regex("(?:open|launch|start|kholo|khol|chalu\\s+karo|chalao)\\s+(.+)").find(low)
                ?: Regex("(.+?)\\s+(?:open\\s+karo|kholo|khol|chalu\\s+karo|chalao)").find(low)
            if (openMatch != null) {
                val appQuery = openMatch.groupValues[1].trim()
                if (appQuery.isNotEmpty()) {
                    if (appQuery.contains("settings") || appQuery.contains("wifi") || appQuery.contains("bluetooth")) {
                        val action = when {
                            appQuery.contains("wifi") -> Settings.ACTION_WIFI_SETTINGS
                            appQuery.contains("bluetooth") -> Settings.ACTION_BLUETOOTH_SETTINGS
                            else -> Settings.ACTION_SETTINGS
                        }
                        context.startActivity(Intent(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        return Pair(true, "$appQuery open kar diya hai.")
                    }
                    val opened = launchInstalledApp(context, appQuery)
                    if (opened != null) {
                        return Pair(true, "$opened open kar diya hai.")
                    }
                }
            }
        }

        return Pair(false, "")
    }

    private fun toggleTorch(context: Context, enable: Boolean): Pair<Boolean, String> {
        return try {
            val cm = context.getSystemService(Context.CAMERA_SERVICE) as? CameraManager
                ?: return Pair(true, "Flashlight available nahi hai.")
            for (id in cm.cameraIdList) {
                val chars = cm.getCameraCharacteristics(id)
                val hasFlash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
                if (hasFlash) {
                    cm.setTorchMode(id, enable)
                    return Pair(true, if (enable) "Flashlight on kar di hai." else "Flashlight band kar di hai.")
                }
            }
            Pair(true, "Is phone mein flashlight control nahi mila.")
        } catch (_: Exception) {
            Pair(true, "Flashlight change karne mein dikkat aayi.")
        }
    }

    private fun launchInstalledApp(context: Context, query: String): String? {
        val pm = context.packageManager
        val mainIntent = Intent(Intent.ACTION_MAIN, null).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = pm.queryIntentActivities(mainIntent, 0)
        val q = query.lowercase(Locale.ROOT).replace("app", "").trim()
        if (q.isEmpty()) return null

        var bestLabel: String? = null
        var bestPkg: String? = null
        for (ri in apps) {
            val label = ri.loadLabel(pm).toString()
            val lblLow = label.lowercase(Locale.ROOT)
            if (lblLow == q) {
                bestLabel = label
                bestPkg = ri.activityInfo.packageName
                break
            }
            if (lblLow.contains(q) && bestPkg == null) {
                bestLabel = label
                bestPkg = ri.activityInfo.packageName
            }
        }
        if (bestPkg != null) {
            val launch = pm.getLaunchIntentForPackage(bestPkg)
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(launch)
                return bestLabel
            }
        }
        return null
    }

    private fun placeCallOrDial(context: Context, target: String): Pair<Boolean, String> {
        val digits = target.filter { it.isDigit() || it == '+' }
        var phoneNumber: String? = if (digits.length >= 3) digits else null
        var displayTarget = target

        if (phoneNumber == null &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED
        ) {
            val cursor = context.contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                arrayOf(
                    ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                    ContactsContract.CommonDataKinds.Phone.NUMBER
                ),
                null,
                null,
                null
            )
            cursor?.use {
                val nameIdx = it.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
                val numIdx = it.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
                val q = target.lowercase(Locale.ROOT)
                while (it.moveToNext()) {
                    val name = it.getString(nameIdx) ?: ""
                    if (name.lowercase(Locale.ROOT).contains(q)) {
                        phoneNumber = it.getString(numIdx)
                        displayTarget = name
                        break
                    }
                }
            }
        }

        if (phoneNumber.isNullOrBlank()) {
            return Pair(true, "$target ka number contacts mein nahi mila.")
        }

        val canCall = ContextCompat.checkSelfPermission(context, Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED
        val intent = Intent(if (canCall) Intent.ACTION_CALL else Intent.ACTION_DIAL).apply {
            data = Uri.parse("tel:$phoneNumber")
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        context.startActivity(intent)
        return Pair(true, if (canCall) "$displayTarget ko call laga rahi hoon." else "$displayTarget ka number dialer mein khol diya hai.")
    }
}
