---
title: "Calibration files"
weight: 70
description: "What each calibration file contains, who can read it, and how to copy or delete it."
---

The installed calibration files are in the state folder. Some commands use a different folder or write no file:

- `calibrate board` writes the board files to the folder of `--out`.
- `calibrate homography --out` writes to that file.
- `solve` and `offset compare` write their results to the session folders that you give. `solve` also installs a result
  that passes.
- `check-gimbal`, `offset show` and `lens focus` write no file.

> [!NOTE]
> **Technical preview.** The calibration is a [technical preview](../concepts/supported-cameras.md#technical-preview).

## The state folder

The first of these values that is set gives the folder:

1. The option `--state`. Put it between `calibrate` and the step.
2. The environment variable `OBSBOT_TINY2_STATE`.
3. The default, `~/.local/state/obsbot-tiny2`.

```sh
obsbot-tiny2 calibrate --state ./calibration lens capture
```

> [!IMPORTANT]
> Only the `calibrate` commands have the option `--state`. The [servers](../servers/_index.md) find the files
> only through `OBSBOT_TINY2_STATE` or the default. In Python, give the folder to `CameraModel.load(folder)`.

```text
~/.local/state/obsbot-tiny2/
  lens.json                    the installed lens calibration
  offset.json                  the installed lens offset
  floor.json                   the installed floor calibration
  homography.json              the installed homography
  lens/<session>/              one session of the lens calibration
    session.json               the board, the focus level and the names of the pictures
    view-01.jpg ...            the pictures of the board
    lens.json                  the result
    undistorted-check.jpg      the last picture without distortion
  offset/<session>/            one session of the offset calibration
    session.json               the board, the settings, the angles and the board corners
    lens.json                  a copy of the lens that the session uses
    offset.json                the result
  floor/<session>/             one session of the floor calibration
    session.json               the marks, the distances, the camera height and the settings
    lens.json                  a copy of the lens that the session uses
    floor.json                 the result
```

The name of a session is the date and the time of its start, for example `20260131-140500`. A second session
in the same second gets `-2` at the end.

A result in a session folder has no effect until a command installs it. The command installs a result that
passes. `solve --force` installs a result that does not pass.

The presets are in the same folder. See
[Files in the state folder](../concepts/architecture.md#files-in-the-state-folder).

## Privacy

The pictures of a lens session show your room. The other files contain no pictures, but they contain
dimensions of the room.

The table is for the files in the state folder. The board files of `calibrate board` get the usual permissions.

| File | Permission |
|---|---|
| Folders that a calibration makes | 0700: only your user can open them |
| JSON files, and the pictures `view-*.jpg` and `undistorted-check.jpg` | 0600: only your user can read and write them |

- The software does not change the permission of a folder that exists already.
- If you copy a file with a different program, the copy can have a different permission.
- These commands show a warning if the state folder is in a git work tree: `capture`, `mark` and `solve` of each step, and
  `homography` without `--out`. The commands `check-gimbal`, `offset show` and `offset compare` show no warning. Do not
  commit these files.

After the lens calibration passes, you can delete the pictures. See [Delete files](#delete-files).

## Which camera does a file belong to?

A calibration belongs to one camera. The files do not record which camera that is. `lens.json` contains the
model name, for example `Tiny 2 Lite`, but no serial number and no USB port. `offset.json` and `floor.json` do
not contain a camera.

Thus the software cannot find files from a different camera. Use one state folder for each camera. A server
refuses the calibration if it opens a camera at a different address. See
[Calibrations of each camera](../guides/several-cameras.md#calibrations-of-each-camera).

## Copy a calibration to a different computer

A calibration is correct for the same camera on a different computer. The floor calibration is correct only if
the camera stays in its position. A copy between two computers is not tested.

1. On the new computer, make the state folder.

   ```sh
   mkdir -p -m 700 ~/.local/state/obsbot-tiny2
   ```

2. On the old computer, copy the installed files. `-p` keeps their permissions. Remove `offset.json` from the
   command if you did not do the offset calibration.

   ```sh
   cd ~/.local/state/obsbot-tiny2
   scp -p lens.json offset.json floor.json user@new-computer:.local/state/obsbot-tiny2/
   ```

3. Lock the focus of the camera at the level of the lens calibration. The level is in `lens.json`, in the key
   `focus`.

   ```sh
   obsbot-tiny2 calibrate lens focus <level>
   ```

If you want to calculate the floor again on the new computer, copy the folder `floor/<session>/` also. The key
`session` of `floor.json` contains the name of the session.

## Delete files

| What you delete | The effect |
|---|---|
| `lens.json` | No calibrated function operates. |
| `offset.json` | `floor.json` keeps the offset that it was made with. Calculate the floor again to remove the offset. |
| `floor.json` | Floor points and room points do not operate. The aim at a pixel operates, but you must give the picture rotation. |
| A folder in `lens/` | You cannot add views to that session or calculate it again. The installed lens has no change. |
| A folder in `offset/` | You cannot calculate or compare that session again. The installed offset has no change. |
| A folder in `floor/` | You cannot calculate that floor again after a new offset. You must mark the floor again. |

To delete the pictures of the room, delete the lens sessions. This also deletes the views, thus you cannot
continue a session after that.

```sh
rm -r ~/.local/state/obsbot-tiny2/lens
```

To delete all calibrations and keep the presets:

```sh
cd ~/.local/state/obsbot-tiny2
rm -rf lens offset floor lens.json offset.json floor.json homography.json
```

## See also

- [Calibration overview](overview.md)
- [Calibration problems](troubleshooting.md)
