package com.tulipagent.app;

import android.annotation.SuppressLint;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;

import java.io.ByteArrayOutputStream;

/**
 * 原生 PCM 录音（16kHz 单声道 16-bit）。
 *
 * Android WebView 远程加载的是明文 HTTP 页面，不是安全上下文，没有 getUserMedia；
 * 因此手机端语音输入改用 AudioRecord 采集：
 * - 一次性模式：stopAsWav() 返回完整 WAV 字节
 * - 流式模式（电话模式）：drainPcm() 反复取出增量 PCM，由前端做本地断句（VAD）
 */
final class VoiceCapture {

    static final int SAMPLE_RATE = 16000;

    private final Object bufLock = new Object();
    private AudioRecord record;
    private Thread thread;
    private ByteArrayOutputStream buffer;
    private volatile boolean capturing = false;
    /** 采集意外中断时的错误信息，供前端展示并触发重试 */
    private volatile String errorMessage = null;

    synchronized boolean isCapturing() {
        return capturing;
    }

    String getError() {
        return errorMessage;
    }

    @SuppressLint("MissingPermission")
    synchronized void start() throws Exception {
        // 上一次采集还没停干净时直接回收，避免快速重拨时误报「正在录音中」
        if (capturing || record != null) {
            stopInternal();
        }
        errorMessage = null;
        int minBuf = AudioRecord.getMinBufferSize(
                SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT
        );
        if (minBuf <= 0) {
            throw new IllegalStateException("设备不支持录音");
        }
        int bufferSize = Math.max(minBuf * 4, SAMPLE_RATE * 2);
        // 优先用 VOICE_COMMUNICATION 音源：系统会启用回声消除/降噪，
        // 电话模式 AI 播报时保留麦克风做「开口打断」不容易被扬声器回声误触发；
        // 初始化或启动失败时退回 MIC。
        AudioRecord recorder = createAndStart(MediaRecorder.AudioSource.VOICE_COMMUNICATION, bufferSize);
        if (recorder == null) {
            recorder = createAndStart(MediaRecorder.AudioSource.MIC, bufferSize);
        }
        if (recorder == null) {
            throw new IllegalStateException("麦克风初始化失败");
        }
        final AudioRecord activeRecorder = recorder;
        record = activeRecorder;
        synchronized (bufLock) {
            buffer = new ByteArrayOutputStream();
        }
        capturing = true;
        thread = new Thread(() -> {
            byte[] chunk = new byte[3200];
            try {
                while (capturing) {
                    int read = activeRecorder.read(chunk, 0, chunk.length);
                    if (read > 0) {
                        synchronized (bufLock) {
                            if (capturing && buffer != null) {
                                buffer.write(chunk, 0, read);
                            }
                        }
                    } else if (read < 0) {
                        markUnexpectedStop();
                        break;
                    }
                }
            } catch (Throwable ignored) {
                markUnexpectedStop();
            }
        }, "tulip-voice-capture");
        thread.start();
    }

    /** 仍在采集状态却读到错误/异常时记录错误并结束采集，避免前端无限轮询空数据 */
    private void markUnexpectedStop() {
        if (capturing) {
            errorMessage = "麦克风采集中断，请检查是否被其他应用占用";
            capturing = false;
        }
    }

    @SuppressLint("MissingPermission")
    private static AudioRecord createAndStart(int source, int bufferSize) {
        AudioRecord recorder = createRecorder(source, bufferSize);
        if (recorder == null) {
            return null;
        }
        try {
            recorder.startRecording();
            if (recorder.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                return recorder;
            }
        } catch (Throwable ignored) {
            // 启动失败（例如音源被占用）：释放后由调用方尝试下一个音源
        }
        try {
            recorder.stop();
        } catch (Throwable ignored) {
        }
        try {
            recorder.release();
        } catch (Throwable ignored) {
        }
        return null;
    }

    @SuppressLint("MissingPermission")
    private static AudioRecord createRecorder(int source, int bufferSize) {
        try {
            AudioRecord recorder = new AudioRecord(
                    source,
                    SAMPLE_RATE,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    bufferSize
            );
            if (recorder.getState() == AudioRecord.STATE_INITIALIZED) {
                return recorder;
            }
            recorder.release();
        } catch (Throwable ignored) {
        }
        return null;
    }

    /** 取出自上次调用以来采集到的 PCM 字节并清空缓冲 */
    byte[] drainPcm() {
        synchronized (bufLock) {
            if (buffer == null) {
                return new byte[0];
            }
            byte[] out = buffer.toByteArray();
            buffer = new ByteArrayOutputStream();
            return out;
        }
    }

    private synchronized byte[] stopInternal() {
        if (!capturing && record == null) {
            return null;
        }
        capturing = false;
        if (thread != null) {
            try {
                thread.join(800);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
        if (record != null) {
            try {
                record.stop();
            } catch (Throwable ignored) {
            }
            try {
                record.release();
            } catch (Throwable ignored) {
            }
            record = null;
        }
        byte[] pcm;
        synchronized (bufLock) {
            pcm = buffer != null ? buffer.toByteArray() : new byte[0];
            buffer = null;
        }
        thread = null;
        return pcm;
    }

    /** 停止录音并返回 WAV 字节；未在录音时返回 null */
    synchronized byte[] stopAsWav() {
        byte[] pcm = stopInternal();
        if (pcm == null) {
            return null;
        }
        return wrapWav(pcm);
    }

    /** 停止流式录音并返回剩余 PCM 字节；未在录音时返回空数组 */
    synchronized byte[] stopStream() {
        byte[] pcm = stopInternal();
        return pcm != null ? pcm : new byte[0];
    }

    synchronized void cancel() {
        stopInternal();
    }

    private static byte[] wrapWav(byte[] pcm) {
        int dataSize = pcm.length;
        byte[] wav = new byte[44 + dataSize];
        writeAscii(wav, 0, "RIFF");
        writeIntLE(wav, 4, 36 + dataSize);
        writeAscii(wav, 8, "WAVE");
        writeAscii(wav, 12, "fmt ");
        writeIntLE(wav, 16, 16);
        writeShortLE(wav, 20, 1);
        writeShortLE(wav, 22, 1);
        writeIntLE(wav, 24, SAMPLE_RATE);
        writeIntLE(wav, 28, SAMPLE_RATE * 2);
        writeShortLE(wav, 32, 2);
        writeShortLE(wav, 34, 16);
        writeAscii(wav, 36, "data");
        writeIntLE(wav, 40, dataSize);
        System.arraycopy(pcm, 0, wav, 44, dataSize);
        return wav;
    }

    private static void writeAscii(byte[] b, int offset, String s) {
        for (int i = 0; i < s.length(); i++) {
            b[offset + i] = (byte) s.charAt(i);
        }
    }

    private static void writeIntLE(byte[] b, int offset, int v) {
        b[offset] = (byte) (v & 0xff);
        b[offset + 1] = (byte) ((v >> 8) & 0xff);
        b[offset + 2] = (byte) ((v >> 16) & 0xff);
        b[offset + 3] = (byte) ((v >> 24) & 0xff);
    }

    private static void writeShortLE(byte[] b, int offset, int v) {
        b[offset] = (byte) (v & 0xff);
        b[offset + 1] = (byte) ((v >> 8) & 0xff);
    }
}
