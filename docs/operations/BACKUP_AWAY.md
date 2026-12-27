# Encrypted copies of the backups, away from this computer

State: prepared. No key is recorded, no destination is approved, the switch is off, and nothing was sent.

The backups of `./dev.sh sandbox backup` lie on the same disk as the application. A copy elsewhere survives the loss of this computer.
It holds everything the application knows, clients included, so it is encrypted here before it leaves, with a public key. This
computer cannot open a copy again; only the private key can, and that stays with its owner.

## What the owner decides

| Question | To know |
|---|---|
| **Where?** An external disk that is kept elsewhere, or a store with an S3 interface | A disk costs only the disk, but somebody has to connect it and carry it away. A store works without that; its operator and region have to be acceptable for client data |
| **Who holds the private key?** | A named person, at least twice (for example a password manager and a sealed print), never on this computer. **Without it every copy is lost for good.** Two or three keys are possible, for example one for a deputy; each opens the copies alone |
| **How long is a copy kept?** | 1 to 3,650 days. It is written to each copy as "keep until". **The application deletes nothing**, here or there. Whoever keeps the destination sets the rule there |
| **What does it cost?** | Unknown until a destination is chosen. To calculate: size of one backup × number kept × price per GB and month, plus reading it back. The newest backup has about 1.2 GB (28 December 2026). Every sending and every look reads the copy back once |

## The steps

1. Install the encryption program once: `winget install FiloSottile.age` (age, BSD-3-Clause licence).
2. **On another device**, make the key pair: `age-keygen -o brain-nexus-key.txt`. The file holds the private key; keep it as decided above.
   Bring only the line that begins with `age1` to this computer, in a text file.
3. `./dev.sh sandbox away key FILE`: asks for name and reason and has a line typed as confirmation. A private key is refused.
4. `./dev.sh sandbox away destination`: asks for kind, address, region and days, then the same confirmation. Nothing is contacted.
   - Disk: the full path of a folder on it. A folder on the disk of the backups is refused; so is another disk in its place later.
   - Store: `https://<host>/<bucket>`. Put its access into a file outside the repository, with the two lines `access_key_id=...` and
     `secret_access_key=...`, and name the path in `BN_BACKUP_AWAY_S3_FILE`. Give that access only the rights to write and read in this one
     bucket, **not to delete**, and switch on object lock or versions at the store: then a break-in here cannot destroy the copies.
5. Set `BN_BACKUP_AWAY_SEND=1`.
6. After a backup: `./dev.sh sandbox away make`, then `./dev.sh sandbox away send`. The copy is read back and compared; only then it counts as sent.
7. `./dev.sh sandbox away look`: reads all copies at the destination again. `./dev.sh sandbox away status`: everything that is recorded.

Give every file with its full path. `key`, `destination` and `stop` are for a person in their own terminal; an AI or CI session is refused. `./dev.sh sandbox away stop` ends the approval.

## Try the return

A copy counts as proven only when it was opened. Do this after the first sending and then regularly, at the latest after every new key:

```bash
./dev.sh sandbox restore-check --encrypted D:/copies/20261228T010203Z.tar.age --identity E:/brain-nexus-key.txt
```

It opens the copy into a private folder, restores it into a throwaway database, compares every table with the state at the time of the backup
and removes both. Bring the private key only for this command and take it away again. From a store, download the file first with the
store's own page. The application itself is not touched; to really go back see `DEPLOYMENT.md` §5.

## What is kept, and what the page says

`.local/backups-away/` holds the encrypted files and `records.jsonl`: key, approvals, each copy with checksum, time, size, content and
"keep until", each sending, look and return. It lies outside the database, because a restored database would not know its newest copies.
Lines are only added and are chained; if one was changed, nothing is sent any more until a person has looked. The last lines cut off as a
whole are not noticed: the copies at the destination are then still there, but no longer listed. The files here need as much
room as the backups; delete them by hand once the copy elsewhere was opened.

Platform → Guardian → Backups shows all of this. "Copy away from the server" is good only when a copy not older than 8 days lies elsewhere
**and** one was opened again. It is critical when a copy was not found again, was changed, or did not fit.

## Limits

- One copy holds at most 5 GB (one upload). A larger backup is refused with that reason.
- The copy holds what the backup holds: the database, the count of its rows, the state file and the media folders of this computer. Secrets
  (`.env`) are not in it; keep them separately. The page names the files of each copy.
- After the loss of this computer the records are lost too; the copies and the private key are enough. On a new computer
  (`./dev.sh sandbox init`) the same `restore-check --encrypted` works and says that it keeps no result.
- Sending is started by a person or by a timer that a person sets up; none is set up here.
- On a server `infra/deploy/backup/backup.example.sh` does this with the same format. It stays a dry run until `BN_BACKUP_DRY_RUN=0`, and
  then refuses until `BN_BACKUP_APPROVED_BY`, `BN_BACKUP_APPROVED_ON`, `BN_BACKUP_REGION` and `BN_BACKUP_KEEP_DAYS` are filled in.
