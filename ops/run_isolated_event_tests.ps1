param(
    [string[]]$TestArguments
)

$ErrorActionPreference = "Stop"
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runId = [Guid]::NewGuid().ToString("N").Substring(0, 12).ToLowerInvariant()
$projectName = "fover-event-$runId"
$databaseName = "fover_event_test_$runId"
$bootstrapRole = "fover_bootstrap_$runId"
$migrationRole = "fover_event_migrate_$runId"
$appRole = "fover_event_app_$runId"
$runDirectory = Join-Path ([System.IO.Path]::GetTempPath()) "fover-event-$runId"
$environmentFile = Join-Path $runDirectory "compose.env"
$composeFile = Join-Path $repositoryRoot "docker-compose.match-test.yml"
$python = Join-Path $repositoryRoot ".venv\Scripts\python.exe"
$postgresPort = 0
$redisPort = 0
$composeStarted = $false
$exitCode = 1

function Get-AvailableLoopbackPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try {
        return [int]$listener.LocalEndpoint.Port
    }
    finally {
        $listener.Stop()
    }
}

function New-RandomHex([int]$byteCount) {
    $bytes = New-Object byte[] $byteCount
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    return [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
}

function Invoke-Compose([string[]]$Arguments) {
    & docker compose --env-file $environmentFile --project-name $projectName --file $composeFile @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose command failed with exit code $LASTEXITCODE."
    }
}

try {
    if (-not (Test-Path $python)) {
        throw "Project virtual-environment Python was not found."
    }
    $dockerContext = (& docker context show).Trim()
    $dockerEndpoint = (& docker context inspect --format '{{.Endpoints.docker.Host}}' $dockerContext).Trim()
    if ($dockerContext -ne "desktop-linux" -or -not $dockerEndpoint.StartsWith("npipe://")) {
        throw "The isolated test runner requires the local Docker Desktop Linux engine."
    }
    $env:DOCKER_CONTEXT = "desktop-linux"

    Get-ChildItem Env: | Where-Object {
        $_.Name -match "^(APP_|FOOTBALL_|API_KEY$|JWT_|GOOGLE_|REDIS_|SCHEDULER_|SQUAD_AUTO_SYNC_|CORS_|ENABLE_API_|NEWS_UPLOAD_|DATABASE_URL$|TEST_DATABASE_URL$|FOVER_EVENT_TEST_|INJURY_AUD02_TEST_DATABASE_URL$|TRANSFER_AUDIT_TEST_DATABASE_URL$|GOOGLE_APPLICATION_CREDENTIALS$)"
    } | ForEach-Object {
        Remove-Item "Env:$($_.Name)" -ErrorAction SilentlyContinue
    }

    $postgresPort = Get-AvailableLoopbackPort
    do {
        $redisPort = Get-AvailableLoopbackPort
    } while ($redisPort -eq $postgresPort)

    $bootstrapPassword = New-RandomHex 24
    $migrationPassword = New-RandomHex 24
    $appPassword = New-RandomHex 24
    $sentinel = New-RandomHex 24

    New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
    $composeValues = @(
        "FOVER_EVENT_TEST_RUN_ID=$runId",
        "FOVER_EVENT_TEST_DB_NAME=$databaseName",
        "FOVER_EVENT_TEST_BOOTSTRAP_ROLE=$bootstrapRole",
        "FOVER_EVENT_TEST_BOOTSTRAP_PASSWORD=$bootstrapPassword",
        "FOVER_EVENT_TEST_MIGRATION_ROLE=$migrationRole",
        "FOVER_EVENT_TEST_MIGRATION_PASSWORD=$migrationPassword",
        "FOVER_EVENT_TEST_APP_ROLE=$appRole",
        "FOVER_EVENT_TEST_APP_PASSWORD=$appPassword",
        "FOVER_EVENT_TEST_SENTINEL=$sentinel",
        "FOVER_EVENT_TEST_PG_PORT=$postgresPort",
        "FOVER_EVENT_TEST_REDIS_PORT=$redisPort"
    )
    [System.IO.File]::WriteAllText(
        $environmentFile,
        ($composeValues -join "`n") + "`n",
        [System.Text.UTF8Encoding]::new($false)
    )
    $initSqlPath = Join-Path $runDirectory "init.sql"
    $initSql = @"
CREATE ROLE "$migrationRole"
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    PASSWORD '$migrationPassword';
CREATE ROLE "$appRole"
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    PASSWORD '$appPassword';

ALTER DATABASE "$databaseName" OWNER TO "$migrationRole";
ALTER SCHEMA public OWNER TO "$migrationRole";
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO "$appRole";
GRANT CONNECT ON DATABASE "$databaseName" TO "$appRole";

ALTER DEFAULT PRIVILEGES FOR ROLE "$migrationRole" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "$appRole";
ALTER DEFAULT PRIVILEGES FOR ROLE "$migrationRole" IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO "$appRole";

SET ROLE "$migrationRole";
CREATE TABLE public.fover_test_run_sentinel (
    run_id text PRIMARY KEY,
    sentinel text NOT NULL
);
INSERT INTO public.fover_test_run_sentinel (run_id, sentinel)
VALUES ('$runId', '$sentinel');
GRANT SELECT ON public.fover_test_run_sentinel TO "$appRole";
REVOKE INSERT, UPDATE, DELETE ON public.fover_test_run_sentinel FROM "$appRole";

CREATE TABLE public.alembic_version (
    version_num varchar(32) PRIMARY KEY
);
INSERT INTO public.alembic_version (version_num)
VALUES ('20261202_squad_auto_sync');

CREATE TABLE public.leagues (
    league_id serial PRIMARY KEY,
    provider varchar(50) NOT NULL DEFAULT 'api-football',
    provider_id varchar(100),
    name varchar(255) NOT NULL
);

CREATE TABLE public.teams (
    team_id serial PRIMARY KEY,
    provider varchar(50) NOT NULL DEFAULT 'api-football',
    provider_id varchar(100),
    name varchar(255) NOT NULL,
    CONSTRAINT uq_teams_provider_provider_id UNIQUE (provider, provider_id)
);

CREATE TABLE public.matches (
    local_match_id serial PRIMARY KEY,
    provider varchar(50) NOT NULL DEFAULT 'api-football',
    provider_fixture_id integer NOT NULL,
    league_id integer NOT NULL REFERENCES public.leagues(league_id),
    match_time timestamptz NOT NULL,
    status varchar(10) NOT NULL,
    home_team varchar(255) NOT NULL,
    away_team varchar(255) NOT NULL,
    home_team_id integer NULL REFERENCES public.teams(team_id),
    away_team_id integer NULL REFERENCES public.teams(team_id),
    home_score integer NOT NULL DEFAULT 0,
    away_score integer NOT NULL DEFAULT 0,
    CONSTRAINT uq_matches_provider_fixture_id UNIQUE (provider, provider_fixture_id)
);

CREATE TABLE public.match_events (
    id serial PRIMARY KEY,
    match_id integer NOT NULL REFERENCES public.matches(local_match_id),
    time_elapsed integer NOT NULL,
    time_extra integer NULL,
    team_id integer NOT NULL,
    team_name varchar(255),
    player_id integer NULL,
    provider_player_id varchar(100),
    player_name varchar(255),
    assist_id integer NULL,
    provider_assist_id varchar(100),
    assist_name varchar(255),
    type varchar(50) NOT NULL,
    detail varchar(255),
    comments text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
RESET ROLE;
"@
    [System.IO.File]::WriteAllText(
        $initSqlPath,
        $initSql,
        [System.Text.UTF8Encoding]::new($false)
    )
    $composeValues += "FOVER_EVENT_TEST_INIT_SQL=$initSqlPath"
    [System.IO.File]::WriteAllText(
        $environmentFile,
        ($composeValues -join "`n") + "`n",
        [System.Text.UTF8Encoding]::new($false)
    )

    $env:APP_ENV = "test"
    $env:SCHEDULER_ENABLED = "false"
    $env:SQUAD_AUTO_SYNC_ENABLED = "false"
    $env:FOOTBALL_API_KEY = "non-production-test-placeholder"
    $env:JWT_SECRET_KEY = "non-production-test-secret"
    $env:GOOGLE_CLIENT_ID = "non-production-test-placeholder"
    $env:FOVER_EVENT_TEST_RUN_ID = $runId
    $env:FOVER_EVENT_TEST_PG_PORT = "$postgresPort"
    $env:FOVER_EVENT_TEST_REDIS_PORT = "$redisPort"
    $env:FOVER_EVENT_TEST_SENTINEL = $sentinel
    $env:FOVER_EVENT_TEST_ALEMBIC_HEAD = "20261202_squad_auto_sync"
    $env:FOVER_EVENT_TEST_DATABASE_URL = "postgresql+asyncpg://${appRole}:${appPassword}@127.0.0.1:${postgresPort}/${databaseName}"
    $env:FOVER_EVENT_TEST_MIGRATION_DATABASE_URL = "postgresql://${migrationRole}:${migrationPassword}@127.0.0.1:${postgresPort}/${databaseName}"
    $env:REDIS_URL = "redis://127.0.0.1:${redisPort}/15"

    foreach ($name in @(
        "DATABASE_URL",
        "TEST_DATABASE_URL",
        "INJURY_AUD02_TEST_DATABASE_URL",
        "TRANSFER_AUDIT_TEST_DATABASE_URL"
    )) {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }

    $composeStarted = $true
    Invoke-Compose @("up", "--detach", "--wait")

    $identityQuery = @"
SELECT current_database() || '|' ||
       current_user || '|' ||
       inet_server_port()::text || '|' ||
       pg_get_userbyid(database.datdba)
FROM pg_database AS database
WHERE database.datname = current_database();
"@
    $probeOutput = & docker compose --env-file $environmentFile --project-name $projectName --file $composeFile exec --no-TTY postgres psql -Atc "SELECT 1;" --username $bootstrapRole --dbname $databaseName
    if ($LASTEXITCODE -ne 0) {
        throw "The disposable PostgreSQL probe failed."
    }
    Write-Host "Disposable PostgreSQL probe: $(($probeOutput | Out-String).Trim())"
    $identityOutput = & docker compose --env-file $environmentFile --project-name $projectName --file $composeFile exec --no-TTY postgres psql -Atc "SELECT current_database() || '|' || current_user || '|' || COALESCE(inet_server_port()::text, '5432') || '|' || pg_get_userbyid((SELECT datdba FROM pg_database WHERE datname=current_database()));" --username $bootstrapRole --dbname $databaseName
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify the new isolated PostgreSQL target."
    }
    $actualIdentity = ($identityOutput | Out-String).Trim()
    $expectedIdentity = @(
        $databaseName,
        $bootstrapRole,
        "5432",
        $migrationRole
    ) -join "|"
    if ($actualIdentity -ne $expectedIdentity) {
        Write-Host "Actual isolated identity: $actualIdentity"
        Write-Host "Expected isolated identity: $expectedIdentity"
        throw "The isolated PostgreSQL target identity or role privileges did not match."
    }

    $roleQuery = @"
SELECT rolname || '|' || rolsuper::text || '|' || rolcreatedb::text || '|' ||
       rolcreaterole::text || '|' || rolreplication::text || '|' || rolbypassrls::text
FROM pg_roles
WHERE rolname IN ('$migrationRole', '$appRole')
ORDER BY rolname;
"@
    $roleOutput = (& docker compose --env-file $environmentFile --project-name $projectName --file $composeFile exec --no-TTY postgres psql --no-align --tuples-only --set ON_ERROR_STOP=1 --username $bootstrapRole --dbname $databaseName --command $roleQuery)
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify the isolated migration and application roles."
    }
    $actualRoles = (($roleOutput | Out-String).Trim() -split "`r?`n" | Where-Object { $_ }) -join "|"
    $expectedRoles = "$appRole|false|false|false|false|false|$migrationRole|false|false|false|false|false"
    if ($actualRoles -ne $expectedRoles) {
        throw "The isolated migration/application role privileges did not match."
    }

    $sentinelQuery = "SELECT run_id || '|' || sentinel FROM public.fover_test_run_sentinel WHERE run_id = '$runId';"
    $sentinelOutput = (& docker compose --env-file $environmentFile --project-name $projectName --file $composeFile exec --no-TTY postgres psql --no-align --tuples-only --set ON_ERROR_STOP=1 --username $bootstrapRole --dbname $databaseName --command $sentinelQuery)
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify the per-run database sentinel."
    }
    $actualSentinel = ($sentinelOutput | Out-String).Trim()
    if ($actualSentinel -ne "$runId|$sentinel") {
        throw "The isolated database sentinel did not match."
    }

    $env:APP_ENV = "test"
    $env:FOVER_EVENT_TEST_MIGRATION_MODE = "1"
    $env:DATABASE_URL = $env:FOVER_EVENT_TEST_MIGRATION_DATABASE_URL
    Remove-Item Env:FOVER_EVENT_TEST_MIGRATION_MODE -ErrorAction SilentlyContinue
    $env:DATABASE_URL = $env:FOVER_EVENT_TEST_DATABASE_URL

    $env:DATABASE_URL = $env:FOVER_EVENT_TEST_DATABASE_URL
    $env:FOVER_EVENT_TEST_REPAIR_LEGACY_SCHEMA = "1"
    Push-Location $repositoryRoot
    try {
        & $python -m pytest `
            tests/test_match_event_team_id_repair_postgresql.py `
            tests/test_match_event_team_id_repair_migration_postgresql.py `
            -q
        if ($LASTEXITCODE -ne 0) {
            throw "Isolated pre-Team-FK repair and migration tests failed."
        }
    }
    finally {
        Pop-Location
    }

    Remove-Item Env:FOVER_EVENT_TEST_REPAIR_LEGACY_SCHEMA -ErrorAction SilentlyContinue
    $env:DATABASE_URL = $env:FOVER_EVENT_TEST_DATABASE_URL
    if (-not $TestArguments -or $TestArguments.Count -eq 0) {
        $TestArguments = @(
            "tests/test_event_team_identity.py",
            "tests/test_match_event_team_id_repair.py",
            "tests/test_match_event_team_id_repair_migration.py",
            "tests/test_final_match_sync_phase3.py"
        )
    }
    Push-Location $repositoryRoot
    try {
        & $python -m pytest @TestArguments -q
        $exitCode = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
catch {
    Write-Error $_
    $exitCode = 1
}
finally {
    if ($composeStarted) {
        try {
            Invoke-Compose @("down", "--volumes", "--remove-orphans")
        }
        catch {
            Write-Error "Could not clean up the exact per-run isolated Compose project."
            $exitCode = 1
        }
    }
    if (Test-Path $runDirectory) {
        Remove-Item -LiteralPath $runDirectory -Recurse -Force
    }
}

exit $exitCode
