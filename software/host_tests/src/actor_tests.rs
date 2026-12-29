use std::{
    convert::Infallible,
    fs,
    num::NonZeroUsize,
    ops::ControlFlow,
    path::Path,
    sync::{mpsc, Arc},
    thread::{self, Scope, ScopedJoinHandle},
};

use crate::{
    active_object::{mailbox, ActiveObject, Address},
    dac::{spawn_dac_worker, DacMessage, DacWorker},
    screen::{spawn_screen_worker, ScreenMessage, ScreenWorker},
    sd::{spawn_sd_worker, SdMessage, SdWorker, MP3_DIR},
    shared_types::Song,
};
use esp_idf_svc::hal::{
    gpio::{Gpio13, Gpio27, Gpio4, Gpio5},
    i2c::I2cDriver,
    i2s::{I2sDriver, I2sTx},
    spi::SpiDriver,
};

// Same capacity as firmware `main.rs`.
fn capacity() -> NonZeroUsize {
    NonZeroUsize::new(8).unwrap()
}

fn launch_dac<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    i2c_bus: I2cDriver<'env>,
    i2s_bus: I2sDriver<'env, I2sTx>,
) -> (Address<DacMessage>, DacWorker<'scope>) {
    let (address, mailbox) = mailbox(capacity());
    (address, spawn_dac_worker(scope, mailbox, i2c_bus, i2s_bus))
}

fn launch_sd<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    bus: &'env SpiDriver<'env>,
    dac_address: Address<DacMessage>,
    mount: &'env str,
) -> (Address<SdMessage>, SdWorker<'scope>) {
    let (address, mailbox) = mailbox(capacity());
    let worker = spawn_sd_worker(scope, mailbox, bus, Gpio13::default(), dac_address, mount);
    (address, worker)
}

fn launch_screen<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    bus: &'env SpiDriver<'env>,
    backlight: Gpio4<'env>,
    sd_address: Address<SdMessage>,
) -> (Address<ScreenMessage>, ScreenWorker<'scope>) {
    let (address, mailbox) = mailbox(capacity());
    let worker = spawn_screen_worker(
        scope,
        mailbox,
        bus,
        Gpio5::default(),
        Gpio27::default(),
        backlight,
        sd_address,
    );
    (address, worker)
}

// Stands in for the SD actor, recording what the screen asks it to do.
fn launch_recording_sd<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    requests: &'scope mut Vec<SdMessage>,
) -> (
    Address<SdMessage>,
    ScopedJoinHandle<'scope, Result<(), Infallible>>,
) {
    let (address, mailbox) = mailbox(capacity());
    let worker = ActiveObject::new("sd", NonZeroUsize::new(8 * 1024).unwrap())
        .spawn_scoped(
            scope,
            mailbox,
            || Ok(()),
            move |_, message| {
                requests.push(message);
                ControlFlow::Continue(())
            },
        )
        .unwrap();
    (address, worker)
}

// Stands in for the screen actor, recording messages sent to it.
fn launch_recording_screen<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    messages: &'scope mut Vec<ScreenMessage>,
) -> (
    Address<ScreenMessage>,
    ScopedJoinHandle<'scope, Result<(), Infallible>>,
) {
    let (address, mailbox) = mailbox(capacity());
    let worker = ActiveObject::new("screen", NonZeroUsize::new(8 * 1024).unwrap())
        .spawn_scoped(
            scope,
            mailbox,
            || Ok(()),
            move |_, message| {
                messages.push(message);
                ControlFlow::Continue(())
            },
        )
        .unwrap();
    (address, worker)
}

// Stands in for the DAC actor, recording messages sent to it.
fn launch_recording_dac<'scope, 'env: 'scope>(
    scope: &'scope Scope<'scope, 'env>,
    messages: &'scope mut Vec<DacMessage>,
) -> (
    Address<DacMessage>,
    ScopedJoinHandle<'scope, Result<(), Infallible>>,
) {
    let (address, mailbox) = mailbox(capacity());
    let worker = ActiveObject::new("dac", NonZeroUsize::new(8 * 1024).unwrap())
        .spawn_scoped(
            scope,
            mailbox,
            || Ok(()),
            move |_, message| {
                messages.push(message);
                ControlFlow::Continue(())
            },
        )
        .unwrap();
    (address, worker)
}

fn songs(count: usize) -> Arc<Vec<Song>> {
    Arc::new(
        (0..count)
            .map(|index| Song {
                path: Default::default(),
                name: format!("Song {index}"),
            })
            .collect(),
    )
}

/// Silent MPEG-1 Layer III stereo frames at 44.1 kHz.
fn write_silent_mp3_file(directory: &Path, filename: &str, frames: usize) {
    let mut frame = [0u8; 417];
    frame[..4].copy_from_slice(&[0xFF, 0xFB, 0x90, 0x00]);
    let mp3_dir = directory.join(MP3_DIR);
    fs::create_dir_all(&mp3_dir).unwrap();
    fs::write(mp3_dir.join(filename), frame.repeat(frames)).unwrap();
}

/// Three silent MPEG-1 Layer III stereo frames at 44.1 kHz.
fn write_silent_mp3(directory: &Path) {
    write_silent_mp3_file(directory, "silence.mp3", 3);
}

// Screen:R0: Given screen on song menu, when select is pressed the software shall play that song

// given_screen_on_song_menu_when_select_is_short_pressed_then_the_song_plays
// py script: grab first word after given to make the module
// py script: grab the whole phrase after when
// py script: sub then with shall
// grabs the calls stack
// outputs a yml with the call stack

#[test]
fn given_system_has_songs_on_sd_when_select_is_short_pressed_then_decoded_audio_reaches_i2s() {
    // Given
    let sd_card = tempfile::tempdir().unwrap();
    write_silent_mp3(sd_card.path());
    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let i2c_bus = I2cDriver::default();
    let i2s_bus = I2sDriver::default();
    let i2c = i2c_bus.bus();
    let i2s = i2s_bus.output();

    thread::scope(|scope| {
        let (dac_address, dac) = launch_dac(scope, i2c_bus, i2s_bus);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);
        let (screen_address, screen) =
            launch_screen(scope, &spi_bus, Gpio4::default(), sd_address.clone());
        sd_address
            .post(SdMessage::FetchSongs(screen_address.clone()))
            .unwrap();

        // When
        screen_address
            .post(ScreenMessage::ShortSelectPress(false))
            .unwrap();

        // Each actor stops after its queue drains and every address to it is dropped.
        drop(screen_address);
        drop(sd_address);
        screen.join().unwrap().unwrap();
        sd.join().unwrap().unwrap();
        dac.join().unwrap().unwrap();
    });

    // Then
    assert_eq!(
        i2c.lock().unwrap().writes.first(),
        Some(&(0x18, vec![0x00, 0x00]))
    );
    let i2s = i2s.lock().unwrap();
    assert!(i2s.enabled);
    assert_eq!(i2s.bytes.len(), 3 * 1152 * 2 * 2);
    assert!(i2s.bytes.iter().all(|&byte| byte == 0));
    // Get call stack - list of all functions invoked in this test = requirement
}

// Messages are the screen's inputs from the button actor; GPIO buttons do not run.
#[test]
fn given_screen_is_on_when_select_is_long_pressed_then_screen_sleeps() {
    // Given
    let spi_bus = SpiDriver::default();
    let backlight_pin = Gpio4::default();
    let backlight = backlight_pin.state();
    let (sd_address, _sd_mailbox) = mailbox(capacity());

    thread::scope(|scope| {
        let (screen_address, screen) = launch_screen(scope, &spi_bus, backlight_pin, sd_address);

        // When
        screen_address
            .post(ScreenMessage::ShortSelectPress(true))
            .unwrap();

        drop(screen_address);
        screen.join().unwrap().unwrap();
    });

    // Then
    assert_eq!(backlight.lock().unwrap().levels, [true, false]);
}

#[test]
fn given_screen_is_on_song_menu_when_up_or_down_is_pressed_then_select_plays_the_highlighted_song()
{
    // Given
    let spi_bus = SpiDriver::default();
    let mut sd_requests = Vec::new();

    thread::scope(|scope| {
        let (sd_address, sd) = launch_recording_sd(scope, &mut sd_requests);
        let (screen_address, screen) = launch_screen(scope, &spi_bus, Gpio4::default(), sd_address);
        screen_address
            .post(ScreenMessage::ShareSongs(songs(3)))
            .unwrap();

        // When
        screen_address.post(ScreenMessage::DownPressed).unwrap();
        screen_address.post(ScreenMessage::DownPressed).unwrap();
        screen_address.post(ScreenMessage::UpPressed).unwrap();
        screen_address
            .post(ScreenMessage::ShortSelectPress(false))
            .unwrap();

        // The screen owns the only SD address, so joining it lets SD stop.
        drop(screen_address);
        screen.join().unwrap().unwrap();
        sd.join().unwrap().unwrap();
    });

    // Then
    assert!(matches!(sd_requests.as_slice(), [SdMessage::DecodeMP3(1)]));
}

#[test]
fn given_sd_has_songs_when_fetch_songs_is_received_then_sd_shares_song_list_with_screen() {
    // Given
    let sd_card = tempfile::tempdir().unwrap();
    write_silent_mp3_file(sd_card.path(), "alpha.mp3", 1);
    write_silent_mp3_file(sd_card.path(), "beta.mp3", 1);
    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let (dac_address, _dac_mailbox) = mailbox(capacity());
    let mut screen_messages = Vec::new();

    thread::scope(|scope| {
        let (screen_address, screen) = launch_recording_screen(scope, &mut screen_messages);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);

        // When
        sd_address
            .post(SdMessage::FetchSongs(screen_address))
            .unwrap();

        drop(sd_address);
        sd.join().unwrap().unwrap();
        screen.join().unwrap().unwrap();
    });

    // Then
    assert_eq!(screen_messages.len(), 1);
    let ScreenMessage::ShareSongs(shared) = &screen_messages[0] else {
        panic!("expected ShareSongs message");
    };
    let mut names: Vec<&str> = shared.iter().map(|song| song.name.as_str()).collect();
    names.sort_unstable();
    assert_eq!(names, ["alpha", "beta"]);
}

#[test]
fn given_sd_has_no_songs_when_fetch_songs_is_received_then_sd_shares_empty_song_list() {
    // Given
    let sd_card = tempfile::tempdir().unwrap();
    fs::create_dir(sd_card.path().join(MP3_DIR)).unwrap();
    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let (dac_address, _dac_mailbox) = mailbox(capacity());
    let mut screen_messages = Vec::new();

    thread::scope(|scope| {
        let (screen_address, screen) = launch_recording_screen(scope, &mut screen_messages);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);

        // When
        sd_address
            .post(SdMessage::FetchSongs(screen_address))
            .unwrap();

        drop(sd_address);
        sd.join().unwrap().unwrap();
        screen.join().unwrap().unwrap();
    });

    // Then
    assert_eq!(screen_messages.len(), 1);
    let ScreenMessage::ShareSongs(shared) = &screen_messages[0] else {
        panic!("expected ShareSongs message");
    };
    assert!(shared.is_empty());
}

#[test]
fn given_sd_has_multiple_songs_when_decode_mp3_is_received_then_sd_streams_selected_song_pcm_to_dac(
) {
    // Given
    let sd_card = tempfile::tempdir().unwrap();
    write_silent_mp3_file(sd_card.path(), "short.mp3", 1);
    write_silent_mp3_file(sd_card.path(), "longer.mp3", 3);
    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let mut dac_messages = Vec::new();

    thread::scope(|scope| {
        let (dac_address, dac) = launch_recording_dac(scope, &mut dac_messages);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);

        // Resolve the index of "longer" without relying on filesystem directory order.
        let (songs_tx, songs_rx) = mpsc::channel();
        let (screen_address, screen_mailbox) = mailbox(capacity());
        let screen = ActiveObject::new("screen", NonZeroUsize::new(8 * 1024).unwrap())
            .spawn_scoped(
                scope,
                screen_mailbox,
                || Ok::<(), Infallible>(()),
                move |_, message| {
                    if let ScreenMessage::ShareSongs(shared) = message {
                        let _ = songs_tx.send(shared);
                    }
                    ControlFlow::Continue(())
                },
            )
            .unwrap();

        sd_address
            .post(SdMessage::FetchSongs(screen_address))
            .unwrap();
        let discovered = songs_rx.recv().unwrap();
        let longer_index = discovered
            .iter()
            .position(|song| song.name == "longer")
            .unwrap();

        // When
        sd_address.post(SdMessage::DecodeMP3(longer_index)).unwrap();

        drop(sd_address);
        sd.join().unwrap().unwrap();
        screen.join().unwrap().unwrap();
        dac.join().unwrap().unwrap();
    });

    // Then: 3 frames * 1152 samples/frame * 2 channels = 6912 interleaved i16 samples.
    let total_samples: usize = dac_messages
        .iter()
        .map(|message| match message {
            DacMessage::PlayChunk(chunk) => chunk.len(),
            DacMessage::TestI2c => panic!("unexpected TestI2c message"),
        })
        .sum();
    assert_eq!(total_samples, 3 * 1152 * 2);
}

#[test]
fn given_sd_has_mp3_with_corrupt_frame_when_decode_mp3_is_received_then_sd_skips_bad_frame_and_continues_streaming(
) {
    // Given: valid frame, frame with invalid Layer III side-info, then another valid frame.
    let sd_card = tempfile::tempdir().unwrap();
    let mut valid_frame = [0u8; 417];
    valid_frame[..4].copy_from_slice(&[0xFF, 0xFB, 0x90, 0x00]);
    let mut corrupt_frame = [0xFFu8; 417];
    corrupt_frame[..4].copy_from_slice(&[0xFF, 0xFB, 0x90, 0x00]);

    let mut mp3_bytes = Vec::with_capacity(417 * 3);
    mp3_bytes.extend_from_slice(&valid_frame);
    mp3_bytes.extend_from_slice(&corrupt_frame);
    mp3_bytes.extend_from_slice(&valid_frame);

    let mp3_dir = sd_card.path().join(MP3_DIR);
    fs::create_dir_all(&mp3_dir).unwrap();
    fs::write(mp3_dir.join("glitch.mp3"), mp3_bytes).unwrap();

    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let mut dac_messages = Vec::new();

    thread::scope(|scope| {
        let (dac_address, dac) = launch_recording_dac(scope, &mut dac_messages);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);

        // When
        sd_address.post(SdMessage::DecodeMP3(0)).unwrap();

        drop(sd_address);
        sd.join().unwrap().unwrap();
        dac.join().unwrap().unwrap();
    });

    // Then: both valid frames still stream to DAC (2 * 1152 * 2 = 4608 samples).
    let total_samples: usize = dac_messages
        .iter()
        .map(|message| match message {
            DacMessage::PlayChunk(chunk) => chunk.len(),
            DacMessage::TestI2c => panic!("unexpected TestI2c message"),
        })
        .sum();
    assert_eq!(total_samples, 2 * 1152 * 2);
}

#[test]
fn given_sd_has_unplayable_mp3_when_decode_mp3_is_received_then_sd_stays_alive_for_valid_song() {
    // Given
    let sd_card = tempfile::tempdir().unwrap();
    write_silent_mp3_file(sd_card.path(), "valid.mp3", 2);
    fs::write(
        sd_card.path().join(MP3_DIR).join("broken.mp3"),
        b"not an mp3",
    )
    .unwrap();
    let mount = sd_card.path().to_str().unwrap();
    let spi_bus = SpiDriver::default();
    let mut dac_messages = Vec::new();

    thread::scope(|scope| {
        let (dac_address, dac) = launch_recording_dac(scope, &mut dac_messages);
        let (sd_address, sd) = launch_sd(scope, &spi_bus, dac_address, mount);

        let (songs_tx, songs_rx) = mpsc::channel();
        let (screen_address, screen_mailbox) = mailbox(capacity());
        let screen = ActiveObject::new("screen", NonZeroUsize::new(8 * 1024).unwrap())
            .spawn_scoped(
                scope,
                screen_mailbox,
                || Ok::<(), Infallible>(()),
                move |_, message| {
                    if let ScreenMessage::ShareSongs(shared) = message {
                        let _ = songs_tx.send(shared);
                    }
                    ControlFlow::Continue(())
                },
            )
            .unwrap();

        sd_address
            .post(SdMessage::FetchSongs(screen_address))
            .unwrap();
        let discovered = songs_rx.recv().unwrap();
        let broken_index = discovered
            .iter()
            .position(|song| song.name == "broken")
            .unwrap();
        let valid_index = discovered
            .iter()
            .position(|song| song.name == "valid")
            .unwrap();

        // When: play the unplayable file first, then the valid one.
        sd_address.post(SdMessage::DecodeMP3(broken_index)).unwrap();
        sd_address.post(SdMessage::DecodeMP3(valid_index)).unwrap();

        drop(sd_address);
        sd.join().unwrap().unwrap();
        screen.join().unwrap().unwrap();
        dac.join().unwrap().unwrap();
    });

    // Then: SD survived the bad file and streamed the valid song (2 * 1152 * 2 = 4608 samples).
    let total_samples: usize = dac_messages
        .iter()
        .map(|message| match message {
            DacMessage::PlayChunk(chunk) => chunk.len(),
            DacMessage::TestI2c => panic!("unexpected TestI2c message"),
        })
        .sum();
    assert_eq!(total_samples, 2 * 1152 * 2);
}

#[test]
fn given_dac_is_powered_on_when_initialized_then_dac_resets_enables_i2s_and_powers_up_outputs() {
    // Given
    let i2c_bus = I2cDriver::default();
    let i2s_bus = I2sDriver::default();
    let i2c = i2c_bus.bus();
    let i2s = i2s_bus.output();

    // When
    thread::scope(|scope| {
        let (dac_address, dac) = launch_dac(scope, i2c_bus, i2s_bus);
        drop(dac_address);
        dac.join().unwrap().unwrap();
    });

    // Then
    assert!(i2s.lock().unwrap().enabled);
    let writes = &i2c.lock().unwrap().writes;
    assert!(writes.iter().all(|(addr, _)| *addr == 0x18));
    // Starts with software reset on page 0.
    assert_eq!(writes[0], (0x18, vec![0x00, 0x00]));
    assert_eq!(writes[1], (0x18, vec![0x01, 0x01]));
    // Ends by powering up DAC, setting initial volume, and unmuting L/R channels.
    assert_eq!(
        &writes[writes.len() - 4..],
        &[
            (0x18, vec![63, 0xD4]),
            (0x18, vec![65, 0xD8]),
            (0x18, vec![66, 0xD8]),
            (0x18, vec![64, 0x00]),
        ]
    );
}

#[test]
fn given_dac_is_initialized_when_play_chunk_is_received_then_pcm_samples_are_streamed_to_i2s_in_order(
) {
    // Given
    let i2c_bus = I2cDriver::default();
    let i2s_bus = I2sDriver::default();
    let i2s = i2s_bus.output();
    let first_chunk = vec![i16::MIN, -1, 0, 1];
    let second_chunk = vec![0x1234, i16::MAX];

    thread::scope(|scope| {
        let (dac_address, dac) = launch_dac(scope, i2c_bus, i2s_bus);

        // When
        dac_address
            .post(DacMessage::PlayChunk(first_chunk.clone()))
            .unwrap();
        dac_address
            .post(DacMessage::PlayChunk(second_chunk.clone()))
            .unwrap();

        drop(dac_address);
        dac.join().unwrap().unwrap();
    });

    // Then: samples arrive in order as little-endian 16-bit PCM bytes.
    let expected: Vec<u8> = first_chunk
        .iter()
        .chain(second_chunk.iter())
        .flat_map(|sample| sample.to_le_bytes())
        .collect();
    let i2s = i2s.lock().unwrap();
    assert!(i2s.enabled);
    assert_eq!(i2s.bytes, expected);
}

#[test]
fn given_dac_is_initialized_when_test_i2c_is_received_then_dac_verifies_readback_and_restores_register(
) {
    // Given
    let i2c_bus = I2cDriver::default();
    let i2s_bus = I2sDriver::default();
    let i2c = i2c_bus.bus();
    i2c.lock()
        .unwrap()
        .readbacks
        .extend([0xDE, 0xAD, 0xBE, 0xEF, 0x00]);

    thread::scope(|scope| {
        let (dac_address, dac) = launch_dac(scope, i2c_bus, i2s_bus);

        // When
        dac_address.post(DacMessage::TestI2c).unwrap();

        drop(dac_address);
        dac.join().unwrap().unwrap();
    });

    // Then: all scripted readbacks were consumed and DATA_SLOT_OFFSET (reg 28) was restored to 0x00.
    let bus = i2c.lock().unwrap();
    assert!(bus.readbacks.is_empty());
    assert_eq!(
        &bus.writes[bus.writes.len() - 2..],
        &[(0x18, vec![28, 0x00]), (0x18, vec![28])]
    );
}
