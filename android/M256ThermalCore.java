package cz.vsb.thermal;

import android.graphics.Bitmap;
import android.graphics.Color;
import java.io.File;
import java.io.FileOutputStream;
import java.io.FileWriter;
import java.io.IOException;
import java.util.Locale;

/**
 * CORE ENGINE pro termokameru AMPBANK M256 (Android/Java)
 * Zpracovává surový USB-UVC rámec (386 řádků) na matici teplot a obraz.
 */
public class M256ThermalCore {

    // --- Fyzické parametry M256 senzoru ---
    public static final int WIDTH = 256;
    public static final int HEIGHT = 192;
    public static final int FULL_FRAME_HEIGHT = 386; // Zjištěno analýzou Windows dumpu
    public static final int RAW_FRAME_SIZE = WIDTH * FULL_FRAME_HEIGHT * 2; // 197,632 bajtů

    // --- Logické offsety rámce ---
    private static final int ROW_STRIDE = WIDTH * 2;   // 512 bajtů na řádek
    private static final int IMAGE_START_ROW = 0;      // Vizuální data (0-191)
    private static final int THERMAL_START_ROW = 194;  // Teplotní data začínají po 2 řádcích metadat

    /**
     * Výsledek zpracování rámce v jedné struktuře
     */
    public static class ThermalResult {
        public float[][] matrix; // Matice 192x256 stupňů Celsia
        public float maxTemp;
        public float minTemp;
        public float avgTemp;
        public int maxPosX, maxPosY;
        public Bitmap visualBitmap;
    }

    /**
     * HLAVNÍ ENTRY POINT: Zpracuje surový byte[] z USB.
     */
    public static ThermalResult processFrame(byte[] rawFrame) {
        if (rawFrame.length < RAW_FRAME_SIZE) return null;

        ThermalResult result = new ThermalResult();
        result.matrix = new float[HEIGHT][WIDTH];
        
        float sum = 0;
        result.maxTemp = -Float.MAX_VALUE;
        result.minTemp = Float.MAX_VALUE;

        // 1. Extrakce teplotních dat (od řádku 194)
        int thermalOffset = THERMAL_START_ROW * ROW_STRIDE;
        for (int y = 0; y < HEIGHT; y++) {
            for (int x = 0; x < WIDTH; x++) {
                int pos = thermalOffset + (y * ROW_STRIDE) + (x * 2);
                
                // Little-Endian (M256: lo je na indexu +1, hi na +0)
                int hi = rawFrame[pos] & 0xFF;
                int lo = rawFrame[pos + 1] & 0xFF;
                
                int rawVal = (lo << 8) | hi;
                float celsius = (rawVal / 64.0f) - 273.15f;
                
                result.matrix[y][x] = celsius;
                
                // Real-time statistika
                sum += celsius;
                if (celsius > result.maxTemp) {
                    result.maxTemp = celsius;
                    result.maxPosX = x;
                    result.maxPosY = y;
                }
                if (celsius < result.minTemp) result.minTemp = celsius;
            }
        }
        result.avgTemp = sum / (WIDTH * HEIGHT);

        // 2. Generování vizuálního obrazu (prvních 192 řádků)
        result.visualBitmap = convertYuyvToBitmap(rawFrame);

        return result;
    }

    /**
     * Exportuje matici do CSV souboru.
     */
    public static void saveMatrixToCsv(float[][] matrix, File file) throws IOException {
        try (FileWriter writer = new FileWriter(file)) {
            for (int y = 0; y < HEIGHT; y++) {
                for (int x = 0; x < WIDTH; x++) {
                    writer.append(String.format(Locale.US, "%.2f", matrix[y][x]));
                    if (x < WIDTH - 1) writer.append(",");
                }
                writer.append("\n");
            }
        }
    }

    /**
     * Uloží vizuální bitmapu jako PNG.
     */
    public static void saveBitmapAsPng(Bitmap bmp, File file) throws IOException {
        try (FileOutputStream out = new FileOutputStream(file)) {
            bmp.compress(Bitmap.CompressFormat.PNG, 100, out);
        }
    }

    // --- POMOCNÉ METODY ---

    private static Bitmap convertYuyvToBitmap(byte[] rawFrame) {
        Bitmap bitmap = Bitmap.createBitmap(WIDTH, HEIGHT, Bitmap.Config.ARGB_8888);
        for (int y = 0; y < HEIGHT; y++) {
            for (int x = 0; x < WIDTH; x += 2) {
                int pos = (y * ROW_STRIDE) + (x * 2);
                
                int y0 = rawFrame[pos] & 0xFF;
                int u  = rawFrame[pos + 1] & 0xFF;
                int y1 = rawFrame[pos + 2] & 0xFF;
                int v  = rawFrame[pos + 3] & 0xFF;

                bitmap.setPixel(x, y, yuvToRgb(y0, u, v));
                bitmap.setPixel(x + 1, y, yuvToRgb(y1, u, v));
            }
        }
        return bitmap;
    }

    private static int yuvToRgb(int y, int u, int v) {
        int c = y - 16;
        int d = u - 128;
        int e = v - 128;
        int r = (298 * c + 409 * e + 128) >> 8;
        int g = (298 * c - 100 * d - 208 * e + 128) >> 8;
        int b = (298 * c + 516 * d + 128) >> 8;
        return Color.rgb(clamp(r), clamp(g), clamp(b));
    }

    private static int clamp(int value) {
        return Math.max(0, Math.min(255, value));
    }
}
