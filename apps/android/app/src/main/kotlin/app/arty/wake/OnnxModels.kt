package app.arty.wake

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtException
import ai.onnxruntime.OrtSession
import android.content.Context
import android.util.Log
import app.arty.core.KeptVoiceModel
import app.arty.core.NumpyFile
import app.arty.core.SpeakerModel
import app.arty.core.VoiceEmbedding
import app.arty.core.VoiceFeatures
import app.arty.core.VoiceModelFile
import app.arty.core.WakeClassifier
import app.arty.core.WakeEmbedding
import app.arty.core.WakeSpotter
import app.arty.core.closedUnless
import java.io.IOException
import java.nio.FloatBuffer

object OnnxModels {
    private const val FOLDER = "wake"
    private const val EMBEDDING_FILE = "$FOLDER/speech_embedding.onnx"
    private const val CLASSIFIER_FILE = "$FOLDER/hey_arty.npz"
    val voice = KeptVoiceModel(::voiceModel)

    fun nameSpotter(context: Context): WakeSpotter? = opened("name") {
        val classifier = WakeClassifier(NumpyFile.readAll(context.assets.open(CLASSIFIER_FILE)))
        val model = Model { environment, options -> environment.createSession(context.assets.open(EMBEDDING_FILE).use { it.readBytes() }, options) }
        WakeSpotter(
            object : WakeEmbedding {
                override fun framesOf(samples: FloatArray) = model.run(FloatBuffer.wrap(samples), longArrayOf(1, samples.size.toLong())) { wakeFramesIn(it) }

                override fun close() = model.close()
            },
            classifier,
        )
    }

    private fun voiceModel(file: VoiceModelFile): SpeakerModel? = opened("voice") {
        val model = Model { environment, options -> environment.createSession(file.file.path, options) }
        SpeakerModel(object : VoiceEmbedding {
            override fun vectorOf(features: Array<FloatArray>): FloatArray {
                val numbers = FloatBuffer.allocate(features.size * VoiceFeatures.MEL_BINS)
                features.forEach(numbers::put)
                numbers.rewind()
                return model.run(numbers, longArrayOf(1, features.size.toLong(), VoiceFeatures.MEL_BINS.toLong())) { voiceVectorIn(it) }
            }

            override fun close() = model.close()
        })
    }

    private fun <T> opened(name: String, open: () -> T): T? = try {
        open()
    } catch (error: OrtException) {
        unusable(name, error)
    } catch (error: IOException) {
        unusable(name, error)
    } catch (error: LinkageError) {
        unusable(name, error)
    }

    private fun unusable(name: String, error: Throwable): Nothing? {
        Log.w("Arty", "the $name model can't run on this phone", error)
        return null
    }

    @Suppress("UNCHECKED_CAST")
    private fun wakeFramesIn(value: Any): Array<FloatArray> =
        (value as Array<Array<Array<FloatArray>>>)[0].let { rows -> Array(rows.size) { rows[it][0] } }

    @Suppress("UNCHECKED_CAST")
    private fun voiceVectorIn(value: Any): FloatArray = (value as Array<FloatArray>)[0]

    private class Model(open: (OrtEnvironment, OrtSession.SessionOptions) -> OrtSession) : AutoCloseable {
        private val environment = OrtEnvironment.getEnvironment().apply { setTelemetry(false) }
        private val session = OrtSession.SessionOptions().use { options ->
            options.setIntraOpNumThreads(1)
            options.setInterOpNumThreads(1)
            open(environment, options)
        }
        private val input = session.closedUnless { it.inputNames.first() }

        override fun close() = session.close()

        fun <T> run(numbers: FloatBuffer, shape: LongArray, read: (Any) -> T): T =
            OnnxTensor.createTensor(environment, numbers, shape).use { tensor -> session.run(mapOf(input to tensor)).use { read(it[0].value) } }
    }
}
