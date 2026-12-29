use std::{
    error::Error,
    fmt, fs,
    io::{Read, Write},
    num::NonZeroUsize,
    ops::ControlFlow,
    path::Path,
    sync::Arc,
    thread::{Scope, ScopedJoinHandle},
};

use crate::{
    active_object::{ActiveObject, Address, Mailbox},
    dac::DacMessage,
    screen::ScreenMessage,
    shared_types::Song,
};
use esp_idf_svc::{
    fs::fatfs::Fatfs,
    hal::{
        gpio::{AnyIOPin, Gpio13},
        sd::{spi::SdSpiHostDriver, SdCardConfiguration, SdCardDriver},
        spi::SpiDriver,
    },
    io::vfs::MountedFatfs,
    sys::EspError,
};
use log::info;

use symphonia::core::{
    audio::GenericAudioBufferRef,
    codecs::audio::AudioDecoderOptions,
    errors::Error as SymphoniaError,
    formats::{probe::Hint, FormatOptions, TrackType},
    io::MediaSourceStream,
    meta::MetadataOptions,
};

pub const MOUNT: &str = "/sdcard";
// Relative to the mount point
pub const MP3_DIR: &str = "mp3_samples/";
const TEST_FILE: &str = "JPODTEST.TXT";
const TEST_DATA: &[u8] = b"jpod sd card test";

#[derive(Debug)]
pub enum SdError {
    Esp(EspError),
    Io(std::io::Error),
    ReadBackMismatch,
}

impl From<EspError> for SdError {
    fn from(error: EspError) -> Self {
        Self::Esp(error)
    }
}

impl From<std::io::Error> for SdError {
    fn from(error: std::io::Error) -> Self {
        Self::Io(error)
    }
}

impl fmt::Display for SdError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Esp(error) => write!(formatter, "ESP-IDF error: {error}"),
            Self::Io(error) => write!(formatter, "filesystem error: {error}"),
            Self::ReadBackMismatch => write!(formatter, "SD read-back mismatch"),
        }
    }
}

impl Error for SdError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            Self::Esp(error) => Some(error),
            Self::Io(error) => Some(error),
            Self::ReadBackMismatch => None,
        }
    }
}

pub type SdWorker<'scope> = ScopedJoinHandle<'scope, Result<(), SdError>>;

pub enum SdMessage {
    FetchSongs(Address<ScreenMessage>),
    DecodeMP3(usize),
}

struct SdFilesystem<MountGuard> {
    _mount: MountGuard,
    songs: Arc<Vec<Song>>,
    dac_address: Address<DacMessage>,
}

impl<MountGuard> SdFilesystem<MountGuard> {
    fn handle_message(&mut self, message: SdMessage) -> ControlFlow<()> {
        match message {
            SdMessage::FetchSongs(screen_address) => {
                if screen_address
                    // Post (address, message)
                    .post(ScreenMessage::ShareSongs(Arc::clone(&self.songs)))
                    .is_err()
                {
                    log::error!("sd: screen worker disconnected");
                    return ControlFlow::Break(());
                }
            }
            SdMessage::DecodeMP3(song_position) => {
                if let Some(song) = self.songs.get(song_position) {
                    decode_to_pcm_and_post(&song.path, &self.dac_address);
                } else {
                    log::warn!(
                        "sd: requested song index {song_position} is out of bounds ({} songs)",
                        self.songs.len()
                    );
                }
            }
        }
        ControlFlow::Continue(())
    }
}

pub fn spawn_sd_worker<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    mailbox: Mailbox<SdMessage>,
    bus: &'env SpiDriver<'env>,
    cs: Gpio13<'env>,
    dac_address: Address<DacMessage>,
    mount: &'env str,
) -> SdWorker<'scope> {
    ActiveObject::new("sd", NonZeroUsize::new(64 * 1024).unwrap())
        .spawn_scoped(
            scope,
            mailbox,
            move || initialize_sd(bus, cs, dac_address, mount),
            SdFilesystem::handle_message,
        )
        .unwrap_or_else(|_| crate::restart_on_failure("Failed to start SD worker"))
}

fn initialize_sd<'spi>(
    bus: &'spi SpiDriver<'spi>,
    cs: Gpio13<'spi>,
    dac_address: Address<DacMessage>,
    mount: &str,
) -> Result<SdFilesystem<impl Sized + 'spi>, SdError> {
    let host = SdSpiHostDriver::new(
        bus,
        Some(cs),
        AnyIOPin::none(),
        AnyIOPin::none(),
        AnyIOPin::none(),
        None,
    )?;
    let card = SdCardDriver::new_spi(host, &SdCardConfiguration::new())?;
    let mounted_fs = MountedFatfs::mount(Fatfs::new_sdcard(0, card)?, mount, 4)?;
    info!("sd: mounted at {mount}");

    let mount = Path::new(mount);
    verify_file_operations(&mount.join(TEST_FILE))?;
    let songs: Arc<Vec<Song>> = Arc::new(collect_songs(mount.join(MP3_DIR))?);
    Ok(SdFilesystem {
        _mount: mounted_fs,
        songs,
        dac_address,
    })
}

fn collect_songs(directory: impl AsRef<Path>) -> Result<Vec<Song>, SdError> {
    let mut songs = Vec::new();

    for entry in fs::read_dir(directory)? {
        let entry = entry?;
        let path = entry.path();

        if entry.file_type()?.is_file() && is_mp3(&path) {
            let name = path
                .file_stem()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            info!("sd: song path={path:?}, display name={name:?}");
            songs.push(Song { path, name });
        }
    }

    Ok(songs)
}

fn verify_file_operations(test_file: &Path) -> Result<(), SdError> {
    fs::File::create(test_file)?.write_all(TEST_DATA)?;

    let mut read_back = Vec::new();
    fs::File::open(test_file)?.read_to_end(&mut read_back)?;
    if read_back != TEST_DATA {
        fs::remove_file(test_file)?;
        return Err(SdError::ReadBackMismatch);
    }
    fs::remove_file(test_file)?;
    info!("sd: write + read-back + delete OK");

    Ok(())
}

fn is_mp3(path: &Path) -> bool {
    match path.extension().and_then(|extension| extension.to_str()) {
        Some(extension) => extension.eq_ignore_ascii_case("mp3"),
        None => false,
    }
}

fn decode_to_pcm_and_post(path: &Path, dac_address: &Address<DacMessage>) {
    let src = match std::fs::File::open(path) {
        Ok(file) => file,
        Err(err) => {
            log::error!("sd: failed to open {}: {err}", path.display());
            return;
        }
    };

    let mss = MediaSourceStream::new(Box::new(src), Default::default());

    let mut hint = Hint::new();
    hint.with_extension("mp3");

    let meta_opts: MetadataOptions = Default::default();
    let fmt_opts: FormatOptions = Default::default();

    let mut format = match symphonia::default::get_probe().probe(&hint, mss, fmt_opts, meta_opts) {
        Ok(format) => format,
        Err(err) => {
            log::error!("sd: unsupported format for {}: {err}", path.display());
            return;
        }
    };

    let Some(track) = format.default_track(TrackType::Audio) else {
        log::error!("sd: no audio track in {}", path.display());
        return;
    };

    let Some(audio_params) = track
        .codec_params
        .as_ref()
        .and_then(|params| params.audio())
    else {
        log::error!("sd: missing audio codec parameters in {}", path.display());
        return;
    };

    let dec_opts: AudioDecoderOptions = Default::default();
    let mut decoder =
        match symphonia::default::get_codecs().make_audio_decoder(audio_params, &dec_opts) {
            Ok(decoder) => decoder,
            Err(err) => {
                log::error!("sd: unsupported codec in {}: {err}", path.display());
                return;
            }
        };

    loop {
        let packet = match format.next_packet() {
            Ok(Some(packet)) => packet,
            Ok(None) => break,
            Err(err) => {
                log::error!("sd: failed to read MP3 packet: {err}");
                break;
            }
        };

        match decoder.decode(&packet) {
            Ok(decoded) => {
                let samples = decoded_to_pcm(decoded);
                let _ = dac_address.post(DacMessage::PlayChunk(samples));
            }
            Err(SymphoniaError::IoError(_) | SymphoniaError::DecodeError(_)) => continue,
            Err(err) => {
                log::error!("sd: failed to decode MP3 packet: {err}");
                break;
            }
        }
    }
}

fn decoded_to_pcm(decoded: GenericAudioBufferRef<'_>) -> Vec<i16> {
    let mut samples = Vec::new();
    decoded.copy_to_vec_interleaved(&mut samples);
    samples
}

#[cfg(all(test, not(target_os = "espidf")))]
mod tests {
    use super::*;
    use crate::active_object::mailbox;
    use symphonia::core::audio::{layouts::CHANNEL_LAYOUT_STEREO, AudioBuffer, AudioSpec};

    #[test]
    fn given_float_stereo_when_converted_to_pcm_then_samples_are_scaled_clipped_and_interleaved() {
        let spec = AudioSpec::new(44_100, CHANNEL_LAYOUT_STEREO);
        let mut decoded = AudioBuffer::<f32>::new(spec, 4);
        decoded.render(Some(1), &[-1.0, 1.0]);
        decoded.render(Some(1), &[-0.5, 0.5]);
        decoded.render(Some(1), &[0.0, 0.25]);
        decoded.render(Some(1), &[-2.0, 2.0]);

        let samples = decoded_to_pcm((&decoded).into());

        // Each frame is left, right; normalized floats scale by 32768 and saturate.
        assert_eq!(
            samples,
            [
                i16::MIN,
                i16::MAX,
                -16_384,
                16_384,
                0,
                8_192,
                i16::MIN,
                i16::MAX
            ]
        );
    }

    #[test]
    fn given_directory_has_mixed_files_and_subdirs_when_collecting_songs_then_only_mp3_files_are_returned(
    ) {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("track1.mp3"), b"").unwrap();
        fs::write(dir.path().join("TRACK2.MP3"), b"").unwrap();
        fs::write(dir.path().join("notes.txt"), b"").unwrap();
        fs::write(dir.path().join("no_extension"), b"").unwrap();
        fs::create_dir(dir.path().join("nested.mp3")).unwrap();

        let songs = collect_songs(dir.path()).unwrap();
        let mut names: Vec<String> = songs.into_iter().map(|song| song.name).collect();
        names.sort_unstable();

        assert_eq!(names, ["TRACK2", "track1"]);
    }

    #[test]
    fn given_writable_mount_when_verifying_file_operations_then_test_file_is_removed() {
        let dir = tempfile::tempdir().unwrap();
        let test_file = dir.path().join(TEST_FILE);

        verify_file_operations(&test_file).unwrap();

        assert!(!test_file.exists());
    }

    #[test]
    fn given_missing_mp3_directory_when_initializing_sd_then_io_error_is_returned() {
        let dir = tempfile::tempdir().unwrap();
        let bus = SpiDriver::default();
        let (dac_address, _dac_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());

        let result = initialize_sd(
            &bus,
            Gpio13::default(),
            dac_address,
            dir.path().to_str().unwrap(),
        );

        assert!(matches!(result, Err(SdError::Io(_))));
    }

    #[test]
    fn given_screen_mailbox_is_closed_when_fetch_songs_is_handled_then_sd_stops_cleanly() {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir(dir.path().join(MP3_DIR)).unwrap();
        let bus = SpiDriver::default();
        let (dac_address, _dac_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());
        let mut sd = initialize_sd(
            &bus,
            Gpio13::default(),
            dac_address,
            dir.path().to_str().unwrap(),
        )
        .unwrap();

        let (screen_address, screen_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());
        drop(screen_mailbox);

        assert_eq!(
            sd.handle_message(SdMessage::FetchSongs(screen_address)),
            ControlFlow::Break(())
        );
    }

    #[test]
    fn given_sd_host_init_fails_when_initializing_sd_then_esp_error_is_returned() {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir(dir.path().join(MP3_DIR)).unwrap();
        let bus = SpiDriver::default();
        bus.fail_next_sd_init();
        let (dac_address, _dac_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());

        let result = initialize_sd(
            &bus,
            Gpio13::default(),
            dac_address,
            dir.path().to_str().unwrap(),
        );

        assert!(matches!(result, Err(SdError::Esp(_))));
    }

    #[test]
    fn given_song_index_is_out_of_bounds_when_decode_mp3_is_handled_then_sd_continues() {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir(dir.path().join(MP3_DIR)).unwrap();
        let bus = SpiDriver::default();
        let (dac_address, _dac_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());
        let mut sd = initialize_sd(
            &bus,
            Gpio13::default(),
            dac_address,
            dir.path().to_str().unwrap(),
        )
        .unwrap();

        assert_eq!(
            sd.handle_message(SdMessage::DecodeMP3(0)),
            ControlFlow::Continue(())
        );
    }

    #[test]
    fn given_missing_song_file_when_decoding_then_sd_returns_without_panicking() {
        let dir = tempfile::tempdir().unwrap();
        let (dac_address, _dac_mailbox) = mailbox(NonZeroUsize::new(1).unwrap());

        decode_to_pcm_and_post(&dir.path().join("missing.mp3"), &dac_address);
    }
}
