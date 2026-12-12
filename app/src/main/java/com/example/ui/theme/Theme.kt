package com.example.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

private val DarkColorScheme =
  darkColorScheme(
    primary = Purple80,
    secondary = PurpleGrey80,
    tertiary = Pink80,
    background = Color(0xFF0A0718),
    surface = Color(0xFF110C24),
  )

// V-MAX-12 Node Alpha V2 — Sand-Atelier Warm Light Color Scheme
private val LightColorScheme =
  lightColorScheme(
    primary = SandEspresso,
    onPrimary = SandCard,
    primaryContainer = SandPill,
    onPrimaryContainer = SandInk,
    secondary = SandTerracotta,
    onSecondary = SandCard,
    secondaryContainer = SandInset,
    onSecondaryContainer = SandInk,
    tertiary = SandSageGreen,
    onTertiary = SandCard,
    background = SandCanvas,
    onBackground = SandInk,
    surface = SandCard,
    onSurface = SandInk,
    surfaceVariant = SandPill,
    onSurfaceVariant = SandTaupe,
    outline = SandBorder,
    outlineVariant = SandBorderStrong,
    error = SandRustCrimson,
    onError = SandCard,
  )

@Composable
fun MyApplicationTheme(
  darkTheme: Boolean = isSystemInDarkTheme(),
  // Disabled by default so the intentional Sand-Atelier & Cyberpunk palettes remain crisp on Android 12+
  dynamicColor: Boolean = false,
  content: @Composable () -> Unit,
) {
  val colorScheme =
    when {
      dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
        val context = LocalContext.current
        if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
      }

      darkTheme -> DarkColorScheme
      else -> LightColorScheme
    }

  MaterialTheme(colorScheme = colorScheme, typography = Typography, content = content)
}
